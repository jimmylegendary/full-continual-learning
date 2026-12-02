# 조사 기록: Melete의 세 기제(schema store, context switch, system 1/2)와 학습 레시피의 설계 선택지 (2026-12-03)

**상태 라벨:** 이 기록은 2026-12-03의 조사 기록이다. 문헌에서 옮긴 것은 **LITERATURE**(확인 수준을 항목마다 적었다), 설계 제안은 **PROPOSAL**, 수치 어림은 **ESTIMATE**다. 구현, 학습, 실험은 없다(**NOT RUN**). 계획 문서 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)와 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)가 이 기록의 절을 번호로 가리킨다. 색인은 [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md)에 있다.

작성: 2026-12-03

저장소: 이 저장소(읽기만. 파일 생성·수정·git 상태 변경 없음)

## 한눈에 보기

1. 결론: 세 기제의 가장 얇은 v0는 문헌의 부품을 이어 붙여 만들 수 있다. 그러나 이어 붙인 전체를 1B 미만 모델에서 보고한 문헌은 찾지 못했다. 이 문서의 v0는 「제안」이고 근거는 부품별로만 있다.
2. schema store v0(제안): context마다 FFN down-proj에 rank-8 LoRA 하나를 만들어 떼어 저장한다. 135M에서 약 1.0MB, 360M에서 약 1.8MB(bf16, 어림). 색인 key는 adapter를 끈 forward의 평균 은닉 상태이고 활성 뉴런 지지 집합도 함께 기록한다. 한 번에 schema 하나만 올린다.
3. 「활성화되는 weight를 모은다」에 가장 충실한 계열은 활성 기반 국소 갱신(MEMOIR·SMF·Locas)이다. 근거는 Locas(0.6B 이상)·SMF(1.3B)·MEMOIR(7B)이고 1B 미만은 ISMF(0.5B, 정량표 없음)·KN(BERT-base 110M cloze)뿐이다. 활성으로 고르는 이득은 작다(Locas Table 2: 0.02~0.04 ppl). 그래서 활성은 주소와 지지 집합으로 기록하고 내용은 LoRA로 두는 혼합을 v0로 제안한다.
4. 조절(online update): 문장 그대로 몇 step 쓰면 질문으로 일반화가 약하다(SEAL Table 2: +0.8pp. Physics of LM Fig 3의 9.7%→96.6%는 증강한 뒤). 소형 모델이 스스로 만드는 증강은 0.6B에서 약하다(BLK Q6). 증강의 출처가 첫 결정 사항이다.
5. 분리 저장의 근거: 한 adapter에 누적하면 0.5B에서 붕괴하고(CDM Table 1·2: ROUGE-L 4~9, base 12.3) context별 adapter는 유지된다(oracle 30.2). 틀린 schema를 올리면 이득이 사라지고 일반능력이 깎인다(BLK Q9, CDM Table 2: CommonsenseQA 47.8→37.3).
6. 판정(context switch): embedding 거리만으로는 「같은 영역·다른 내용」을 못 가른다(UPP Table 2: AUROC 0.550). v0는 cosine으로 후보를 뽑고, 올린 뒤 token별 예측 개선·악화로 검증하는 규칙이다. 놀람이 너무 크면 조절이 아니라 형성으로 보내는 상한은 신경과학 두 갈래(Gershman 2017, SLIMM)에서 온 유추다.
7. 되묻기: 묻는지는 규칙이, 문장은 틀과 slot이 정한다. 1B 미만 선례는 찾지 못했다. 지표는 되묻기 재현율·정밀도, 불필요한 되묻기율, Composite Risk다.
8. system 1/2: 학습 없는 조기 종료는 파국이고(LayerSkip Table 2: 1B 중간층 ppl 2.2e5), 재귀 개조는 10^10 token급이며(RR 520억, RRT 150억), 135M에서 MoR은 vanilla보다 나쁘다(MoR Table 9). 그래서 v0는 깊이를 줄이지 않고 어려운 경우에 계산을 더한다(쓰기 step, 검증 forward, 감쇠 loop 창). 계산량의 순서만 보이고 품질은 약속하지 않는다.
9. Sleep: store는 지우지 않는다. 병합은 고정 rank에서 손실이 크고(LM Table 3, hypernet 생성 LoRA 기준: N=5에서 22~30 대 oracle 66.8) 증류와 교차 replay가 정석이다. 공고화 시험은 「Sleep 뒤 store 항목 제거」다.
10. HOPE(Sleep)와의 차이는 같은 빠른 level·같은 쓰기 규칙 위에서 세 곳으로 좁혀진다: 떼어 저장·올리기, 쓰기를 거르는 판정, 경우별 계산. `mel-nostore`가 첫 곳의 순수 절제다.
11. 가장 큰 불확실성: 1B 미만에서 (가) 몇 step 쓰기가 다른 표면의 질문으로 이어지는가, (나) 신호가 이웃 context를 가르는가, (다) loop 개조가 해롭지 않은가. 하루짜리 spike 5개(S1~S5)가 가장 싸게 확인한다.
12. 계획 문서가 가져갈 것: C8의 v0 사양표와 비용식, arm별 인과 시험표와 실패 해석, spike 5개와 전환 조건, 결정 요청 6개(§12).

## 0. 읽는 법

### 0.1 확인 수준 (지시문의 7단계)

| 수준 | 이번 조사에서의 뜻 |
|---|---|
| 본문 일부 | alphaXiv answer_pdf_queries(또는 같은 도구로 연 공개 PDF)가 돌려준 해당 쪽의 원문을 읽었다. 질문마다 일부 쪽만 돌아오므로 「본문 전체」라고 쓰지 않는다. 괄호에 절·식·표 번호를 적는다 |
| 초록만 | 초록 또는 서지 쪽만 읽었다 |
| 공개 페이지 | 모델 카드·config 등 공개 웹 페이지를 읽었다 |
| 2차 출처 | 다른 논문이 인용한 내용이나 검색 결과 요약이다 |
| 코드 열람 | 이번 조사에서는 한 건도 없다. 남의 코드를 내려받지도 실행하지도 않았다 |
| 미확인 | 읽지 못했거나 읽었어도 확인되지 않았다 |

### 0.2 표기

- 「명시 없음」 = 열람한 쪽에 적혀 있지 않다. 「찾지 못함」 = 검색·열람했으나 그런 보고를 발견하지 못했다. 둘은 「없다」와 다르다.
- 「어림」 = 내가 계산한 값이다. 식을 붙인다. 「제안」 = 내 설계 제안이다. 「근거 없는 제안」 = 문헌 근거 없이 내가 세운 것이다.
- 「<1B」 칸 = 파라미터 1B 미만 모델에서의 보고 여부(있음 / 없음 / 찾지 못함 / 명시 없음). 큰 모델의 결과를 소형에 옮겨 쓰지 않는다.
- 논문 번호: 저장소 catalog.tsv에 있는 것은 그 ID(A42 등)로, 없는 것은 이 조사에서 새로 더한 번호(A101 ~ A127, S222 ~ S226, N40 ~ N42. 조사 때의 가칭과의 대응은 [id-map.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/id-map.tsv))로 부른다. 본문에서는 약칭을 쓰고 §11의 표에서 번호와 맞춘다.
- 이번 조사에서 읽은 논문은 52편(본문 일부)이고 1편(Sinclair & Barense 2019)은 검색 결과 요약만 봤다. 지시문의 조사 항목 C1~C8 전부를 다룬다. Sleep·HOPE·Titans 원문의 세부는 다른 조사(hope-sleep-sources.md)의 몫이라 건드리지 않았다.
- 경고: 다음 문헌은 공개 직후라 심사·재현 확인이 약하다고 볼 근거가 있다. ReCoLoRA(단일 저자 preprint), Improving SMF(학생 프로젝트 수준), Engram-neuron 논문(언어모델 아님, 비교용 기록).

### 0.3 이 조사의 한계 (미리)

- 실험은 하지 않았다(GPU·가중치 다운로드 금지). 모든 비용·크기·시간은 문헌 값 또는 식으로 어림한 값이다.
- 수치는 열람한 쪽에 적힌 것만 옮겼다. 표 전체를 확인했다는 뜻이 아니다.
- 모델 크기·구조: SmolLM2-135M(d=576, ffn=1536, 30층, head 9/KV 3, vocab 49152, tied embedding), SmolLM2-360M(d=960, ffn=2560, 32층, head 15/KV 5)이다. 근거는 MoR Table 6(본문 일부)과 SmolLM2 config.json(공개 페이지, 이 세션 앞부분에서 열람)이다.

## 1. 사용자 원문 기준과 저장소 제약 (설계의 잣대)

| 기준 | 내용 | 이 문서에서의 쓰임 |
|---|---|---|
| U1 schema 정의 | 「model이 추론시 활성화되는 weight를 어떠한 방식으로 모아서 schema로 정의하고」 | C1 충실도 평가, v0 지지 집합 |
| U2 단조 증가·offload | 「서로 다른 schema가 시간축에 따라 단조 증가할텐데 이런 schema를 외부 dram으로 offloading하고 그걸 가져다 쓰는 방식」 | C8-1 byte 어림, 상주·내린 것·보관 |
| U3 세 경우 | 「a. 적합한 schema를 찾았고 추가제공할 정보가 없는 상황 = 동화 작용으로 추론, b. 찾았고 추가 제공할 정보가 있는 상황 = 조절 작용으로 schema를 online update, c. 찾지 못한 상황 = AI가 스스로 잘 알지 못한다, 혹시 이런걸 말하는거냐(그래도 가장 유사한 schema를 기반으로 추론해서 질문)」 | C3 규칙, C4 되묻기 |
| U4 system 1/2 | 「loop transformer(mixture of recursion), mixture of depth의 개념」, 「동화로 판단되면 loop이 적고, depth도 적고… 조절이 그다음 빠른판단, schema matching이 실패한… 가장 느린 판단」 | C5 |
| U5 형성 경로 | 「(어떻게 판단하고 forward pass는 어떻게 하고 이런건 해보면서 결정해봐야함. 근간은 schema formation시 뇌과학이론들을 참고해볼 수 있을듯)」 | C7, 형성 v0는 출발점일 뿐 |

저장소 제약(읽은 문서: [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md), [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1, [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md), [13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md), catalog.tsv):

- store v0 = context별 빠른 level 변화량을 low-rank로 떼어 저장(가정 D-51 추천안 (i)). 상주(GPU)·내린 것(host DRAM)·보관(디스크) 세 층. host gate에는 GPU가 없어서 「내리기·올리기」는 활성 영역·host 메모리 저장소·디스크 사이의 이동이다(D-59 (a)).
- context switch v0 = 정합도(서명과 key의 정합)와 올린 뒤의 예측 오차라는 두 신호의 임계값(T20). 형성 응답은 세 요소(잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문)이고 새 schema는 사용자 답이나 추가 경험 뒤에 만든다(D-57 추천안).
- system 1/2 v0 = 경우별 loop r ∈ {1,2}와 depth 선택, 짧은 적응 학습을 같은 학습 예산에 포함(T21).
- 보장: (8) 내린 schema를 다시 올리면 같다, (9) 조절은 올린 그 schema만 바꾸고 다른 schema의 bytes는 그대로다, (10) 형성 응답은 세 요소를 갖는다, 함수 보존(얹은 직후 출력이 기반과 허용오차 안에서 같다).
- arm: mel-full, mel-nostore, mel-noswitch, mel-alwayswrite, mel-fixdepth, mel-nosleep, mel-untrained, (선택) mel-noask, 진단 mel-oracle, hope, hope-nosleep, 그리고 Transformer 군(base, ctx-full, ctx-compact, rag, agent, np0).
- 상한: 등급 2(합성·단일 구조 family·소형 기반·제한 seed). 「schema가 형성됐다」 「계산 절감」 「빠른 판단」이라 쓰지 않는다.

## 2. C1. schema를 weight로 정의하고 저장하는 방식

### 2.1 결론 먼저 (문헌의 주장과 내 해석을 나눈다)

- (문헌) 문서·context 하나마다 따로 학습한 LoRA를 골라 올리는 방식이 가장 많이 검증됐다(BLK, CDM, PRAG). 같은 규모에서 한 adapter에 누적하는 방식은 무너진다(CDM Table 1, 0.5B).
- (문헌) 문서에서 LoRA를 바로 만들어 내는 hypernetwork는 forward 한 번(1초 미만)이지만 메타학습이 크고(D2L 28B token) 합산하면 붕괴하며 1B 미만 보고가 없다.
- (문헌) 활성 기반 국소 갱신은 사용자 문장에 가장 가깝지만 소형 drop-in 증거가 없다. 혼합(Locas·MEMOIR)은 있다. 활성으로 고르는 이득은 작다(Locas Table 2).
- (제안) 첫 구현은 「활성에서 주소와 지지 집합을 만들고 내용은 gradient LoRA로 쓰는」 혼합이다. 근거는 부품별이다.

### 2.2 (가) context별 low-rank 변화량 — 표

| 논문(번호) | schema 단위 | 만드는 법·online 여부 | 크기 | 섞기·간섭 | 저장·적재 비용 | <1B 보고 | 수준·위치 |
|---|---|---|---|---|---|---|---|
| BLK(A102) Understanding LoRA as Knowledge Memory | 문서·context 하나당 LoRA(rank 2~1024) | gradient 학습, 합성 QA·요약·재작성 data. 오프라인(online 아님) | 용량은 rank에 따라 늘지만 유한. token/param 효율은 낮은 rank에서 최대(§4 Q1~Q3, Fig 3) | oracle routing 99.8% 대 ICL 32.2% 대 단일 LoRA 6.2%(§6 Q8). BGE routing 4.94 < 단일 5.24 < 완전 routing 5.92(Q9, Fig 6). 병합 수가 늘면 recall↑·간섭↑(Q10~11, §8) | 미리 올려 두면 ICL보다 총 시간이 짧다(Q15, 8B) | 있음: Qwen3-0.6B PaperQA 3.51(Q6, Fig 5). Llama-3.2-1B NarrativeQA 단일 LoRA 23.81 > multi top-1 16.87(§7 Table 2) | 본문 일부(§4~7, App E 요약) |
| PRAG(A109) | 문서 하나당 LoRA(rank 2, FFN만) | 문서→재작성 1 + QA 3 생성→문서·질문·답 전체 LM loss(Eq 5). 오프라인 | 크기(byte) 명시 없음 | top-k LoRA 합산(Eq 6). QA 생성이 재작성보다 중요(Fig 3) | 문서 1개 parameterize ≈ 문서 token 수의 12배(12·d) 디코딩 token 상당(§3.4.1). 적재·병합 0.32초(Llama3-8B, §5.5) | 없음(최소 LLaMA-3.2-1B-Instruct) | 본문 일부(§3~5) |
| TempLoRA(A108) | 생성 중 하나의 임시 LoRA(끝나면 폐기) | online: chunk 1024 token마다 직전 1024 token→chunk를 2 epoch(Alg 1, rank 64, lr 5e-5) | byte 명시 없음 | 한 module을 계속 갱신하는 누적형. epoch 과다 시 파국(Fig 2). 문맥이 window 안이면 무용(§3.3) | 7B에서 1K token 갱신 1.67~14초(A800, Table 5) | 이 논문엔 없음(Llama2 7B 등). Locas Table 1이 Qwen3-0.6B에서 재현(4.3배 시간) | 본문 일부(§2~3). v1·v2는 arXiv 관리자가 철회(alphaXiv 공지), v3를 열람 |
| CDM(A106) Context Distillation as Latent Memory Mgmt | 문서마다 독립 LoRA(rank 64, 전 선형층) | teacher(base+context)에 KL 증류. 문서당 합성 질의 \~1000, 10 epoch(Table 4\~5). 오프라인 | byte 명시 없음 | 누적형(한 adapter에 순차 증류)은 붕괴: Qwen2.5-0.5B NarrativeQA ROUGE-L 4\~9(base 12.26), SQuAD F1 0.6\~1.3(Table 1·2). 독립 adapter: oracle 30.22, retrieval@3 23.57, ICL 39.64. 항상 켜면 CommonsenseQA 47.80→37.30, self-gating 뒤 45.62. 누적형 baseline(TempLora·InfiniteICL·TempLoraCD)은 CommonsenseQA가 19.5\~20.6%로 무너진다(Table 2, 0.5B) | cache 공유 시 성능 유지(Table 3) | 있음: Qwen2.5-0.5B(L40 1장) | 본문 일부(§2~4, App C·F) |
| Cartridges(A66) | context별 학습 KV prefix | SELF-STUDY(합성 대화+context distillation). 오프라인. 8B 기준 8×H100 1노드 약 30분(§6) | KV cache 대비 38.6배↓(ICL 동급 품질) | 독립 cartridge를 이어 붙여 조합(Fig 7). LoRA보다 MMLU 보존이 좋다: 54.7→54.3(prefix) 대 →45.3(LoRA)(§5.3). NTP로 학습한 cartridge는 외우되 일반화 못 한다(Fig 3) | 위 | 없음(3B·8B) | 본문 일부(§1~5, App A) |
| T2L(A65) | 과제 설명 → LoRA | hypernet forward 1회(설명 embedding→rank 8 q/v LoRA). 재구성 학습은 새 과제 일반화 실패, SFT 학습은 성공(§3.3, §5.4) | hypernet 4.92M(S)~55.25M(L) params(App F) | oracle 과제별 LoRA 75.8 대 T2L(SFT) 67.7(Table 2) | 479 LoRA 재구성 약 10시간(H100 1장, App H) | 없음(Mistral-7B, Gemma-2-2B) | 본문 일부 |
| D2L(A101) Doc-to-LoRA | 문서→LoRA(rank 8, MLP down-proj) | hypernet forward 1회(frozen LLM 층별 token activation→Perceiver→LoRA, §3.2 Eq 5\~8). 내재화 지연 <1초(§5.1.1). 메타학습 28.0B token·8 GPU·100K step(App B.1\~B.2) | hypernet 309M params. adapter 9.6MB(Gemma-2B; D2L-A Table 18) | 긴 문서는 chunk별 LoRA를 rank 방향으로 이어 붙임(Eq 9, NIAH 40K token). 문서 여럿 합산은 붕괴(D2L-A Table 10: K=1 F1 .755, K=8 .200; K^-0.5 정규화 시 K=8 .283) | SQuAD에서 ICL 대비 82.5%(§5.1.1) | 없음(Gemma-2-2B, Mistral-7B, Qwen3-4B) | 본문 일부(§2\~5, App B\~E) |
| GA(A115) Generative Adapter | 층별 hidden의 outer-product 합(2차 통계) S_t → LoRA꼴 W_Δ | forward만(Eq 1~4), chunk마다 누적(streaming). SVD 정규화 필수(Table 2: 재구성 ppl Frobenius 7.72 대 SVD 1.75) | generator ≈500M, adapter 32M params(§3) | MSC F1: closed-book 8.1, GA 40.2, 전체 대화 prompting 66.0(Table 1) = 정보 손실이 크다 | 학습 8×H100 약 20시간(App B) | 없음(Mistral-7B, Llama2-7B) | 본문 일부(§1\~5, App A\~C) |
| O-LoRA(A46) | 과제별 LoRA, 이전 LoRA 열공간과 직교 | gradient+L_orth(λ=0.5, Eq 3~9). 학습 때 과제 경계 필요(Limitations) | rank 2~16 큰 차이 없음(Table 5) | T5-large 770M 5과제: O-LoRA 75.8 대 IncLoRA 66.4 대 SeqLoRA 43.7(Table 2). 15과제는 69.6 대 per-task FT 78.1 | — | 있음: T5-base 220M 74.7(Table 4, 분류) | 본문 일부 |
| ReCoLoRA(A123) | (a) slow 주성분+frozen residual+fresh fast adapter, (b) TaskBank = 과제별 branch | 과제 경계마다 현재 유효 weight를 SVD로 다시 분해(Eq 10~12). 과제 경계 필요 | TaskBank branch 15.3M params/과제(Qwen3-8B, Table 3) | TaskBank(oracle routing) final avg 0.8957·forgetting 0.0000 대 O-LoRA 0.8722·LoRA 0.8634(Table 3). recursive는 Llama-3.1-8B에서 LoRA r64보다 평균 소폭 낮음(§5.3) | SVD 비용 명시 없음 | 없음(7~8B, GLUE 분류, 단일 저자 preprint) | 본문 일부(§1~6) |
| LM(A107) Latent Merger | 병합: N개 adapter → 고정 rank 하나 | D2L Gemma-2B SQuAD F1(Table 3): oracle 66.8. N=2: Latent Merger 50.7, SVD-compress 48.5, TIES 43.7. N=5: 29.8/22.0/21.9. N=10: 21.0/15.5/16.4. rank concat(무보정) N=10: 0.6 | — | gradient 학습 LoRA는 거의 직교(코사인 +0.005~+0.025), hypernet LoRA는 정렬(D2L +0.144, SHINE +0.888)(Table 1) | — | 없음(≥2B) | 본문 일부 |
| ReLoRA(A125) | merge-and-reinit: W←W+s·A·B 뒤 A 재초기화, B=0 | 사전학습·파인튜닝용. optimizer 상태 99% magnitude pruning+jagged lr 필수(Table 6: reset만 하면 발산) | rank 128(권장 64~128, App A) | 파인튜닝에서는 LoRA보다 낫지 않다(Table 8). 100 iter마다 합치는 online 변형이 더 나쁘다(Table 5) | — | 있음: 60M~350M 사전학습(Table 2), T5 220M·770M 파인튜닝(Table 8) | 본문 일부(§2\~4, App A\~B) |

### 2.3 (나) 활성 기반 국소 갱신 — 표

| 논문(번호) | schema 단위 | 만드는 법·online 여부 | 크기·간섭 | 비용 | <1B 보고 | 수준·위치 |
|---|---|---|---|---|---|---|
| SMF(A42) | memory layer slot value 중 입력에 특이하게 많이 접근된 상위 t개 | TF-IDF 점수(§4)로 slot 선택, 나머지 stop-grad, SGD. t=500(사실)·10000(문서). batch 단위 online 가능 | 활성 파라미터 32,768 대 FFN 50M(§5). NQ F1 하락: full FT 89%, LoRA 71%, SMF 11%(초록, Fig 3). 사실 하나의 core set ≈ 100~500 index(Table 1) | memory-layer 모델(1.3B) 필요, dense 모델 drop-in 아님(§7) | 없음(1.3B). ISMF(A111)가 Qwen-2.5-0.5B-Instruct의 FFN 3개를 memory로 교체+healing 20,000 샘플(정량표 없음) | 본문 일부(§3~6) |
| ROME(A126)·MEMIT(A87) | W_down의 key–value 변화. ROME rank-one, MEMIT는 층 R={3..8}에 분산. key k\* = 비선형 뒤 FFN 활성의 평균(subject 마지막 token) | closed form Δ = R Kᵀ(C0 + K Kᵀ)⁻¹(MEMIT Eq 14), C0 = λE[kkᵀ], λ=1.5e4. value v\*는 gradient로 최적화(MEMIT Eq 16, 25 step) | edit당 rank 1. MEMIT 10,000 edit(GPT-J): score 85.8, efficacy 98.9, paraphrase 88.6, specificity 73.7(Table 2). 후기 층·attention 편집은 약하다(MEMIT App F) | ROME ≈ 4초/edit(GPT-J), MEMIT z 계산 6.54시간+적용 0.90시간/10,000(MEMIT App B) | 편집 평가는 GPT-2 XL 1.5B 이상. causal trace만 GPT-2 Medium·Large(ROME App B.3) | 본문 일부. 한계: (s,r,o) 사실만, implication 일반화는 평가하지 않음 |
| KN(A127) Knowledge Neurons | 사실당 FFN 중간 뉴런 약 4개(integrated gradients, 여러 prompt에서 공유된 것만) | 사실당 13.3초(9 prompt, V100). 억제 −29.03%, 증폭 +31.17%(Fig 4~5). 수정 성공률 34.4%(Table 6) | 4.13개/사실 | — | 있음: BERT-base 110M cloze(encoder) | 본문 일부. ROME Table 4: GPT-2 XL에서 KN 편집은 효과 없음(ES 28.7) |
| MEMOIR(A110) | residual memory W_m의 열 부분집합(TopHash 마스크) | 0 초기화 W_m(Eq 2), 마스크 M=π(top-k(abs(a)))(Eq 3). 추론 때 마스크 겹침 R_match≥τ일 때만 활성(Eq 4) | k=4096/14336(LLaMA-3 FFN). 조건부 활성화 제거 시 Gen .85→.77, Loc 1.00→.68(Table 5). TopK .90·Random .54·Hash .75·TopHash .93(Table 12). 15,000 순차 편집 | 마스크 DB 보관 | 없음(7~8B). 단일 층만 수정이 한계 | 본문 일부 |
| MEND(A116) | 편집기(작은 MLP)가 gradient rank-1 합을 변환 → 마지막 2~3 block MLP에 반영 | 편집 1회 = forward+backward 1회+작은 MLP. 편집기는 사전 meta-학습(§3.1 Eq 2~3) | batched 편집은 합산: BART-base 25개 ES 0.89, 125개 0.67(Table 5). GPT-J 10,000 edit에서는 효과 거의 없음(MEMIT Table 2: ES 15.7) | 단일 GPU 하루 안에 10B+ 편집기 학습 | 있음: BERT-base 110M, BART-base 139M(zsRE ES 0.98), distilGPT-2 82M(ES 0.86)(Table 4) | 본문 일부. locality 평가가 쉬운 음성 예시뿐(§6) |
| FWP(S225) Linear Transformers = Fast Weight Programmers | 선형 attention의 fast weight W | 가산 outer-product(Eq 9~11) 또는 delta rule(Eq 24: W += β(v−Wφ(k))⊗φ(k)). β = 쓰기 강도 | d_dot 초과 저장 시 검색 오류(§4.1). WikiText-103 ppl(small D=128/medium D=256): Linear 38.3/33.0, Delta 35.5/31.5, Transformer 34.1/29.6(Table 2) | — | 있음: 40M~90M 처음부터 학습 | 본문 일부 |
| TTT-EC(S224) | 같은 key의 값을 바꾸는 쓰기 규칙 | dot-product 목적 = 가산, 제곱오차 = delta rule(Eq 1~4). 새 값 우세 margin: delta 0.738 대 가산 0(±0.001)(§4.4) | TTT-Linear-760M/1.3B에서 보정 성분을 빼면 ppl +2.8\~2.9%, fast weight 동결 4.2\~4.5배(Table 2) | — | 있음: 760M(처음부터 학습한 TTT-Linear) | 본문 일부. 실제 사실 수정(contradiction)은 평가하지 않음(§6) |
| IP-TTT(S222) | W_down 제자리 갱신(문서 경계에서 reset) | ΔW = η V̂ᵀ Z(Eq 1·5), Z = FFN 중간 활성, V̂ = Conv1D(X0)W_target(다음 token 쪽 목표), chunk 512~1024. backprop 불필요. LM-aligned 목표가 정답 logit을 올린다(Thm 1) | RULER 128K: 74.8→77.0(Qwen3-4B-Base, Table 1). 층의 1/6에만 적용(4B) | — | 없음(4B~14B) | 본문 일부 |
| Select-TTT(S223) | 위 쓰기의 chunk별 배수 | λ_i = softmax(query-CE) clip(Eq 6) | LongMemEval-S(Llama-3.1-8B): 균일 쓰기 33.4→33.6, 정답 chunk 쓰기를 키우면 37.8, 무관 chunk 쓰기를 키우면 29.6(§3, Fig 1) | — | 없음(8B, 4B) | 본문 일부 |
| Locas(A103) (혼합) | top-r 활성 FFN 행을 복제(K,G)하고 0 초기화 V를 붙인 병렬 GLU 분기 | 스트림을 forward해 중요도 α_j = mean abs(σ(W_G a)⊙(W_K a))로 상위 r 선택(§2.4), 일반 backprop으로 갱신(§2.5). V=0이라 함수 보존 | params = 3·L·d·r(r=64: 135M급 3.3M, 360M급 5.9M — 내 계산). PG-19 ppl@200K, Qwen3-0.6B-Base: truncation 27.28, TempLoRA 25.22(36.7M, 4.3배), Locas 25.00(5.5M, 1.4배)(Table 1). 선택 ablation(1.7B): 무메모리 20.50, 가우시안 19.90, 랜덤 행 복제 19.06, Top-K 19.04(Table 2). PG-19 한 권 뒤 MMLU 60.4→60.2 대 TempLoRA 59.8(Table 4) | 1.4배 시간 | 있음: Qwen3-0.6B-Base | 본문 일부(§2, Table 1~4) |

### 2.4 (다) 선택되는 expert 블록 — 표

| 논문(번호) | 단위 | 선택·생성 규칙 | 결과 | <1B | 수준·위치 |
|---|---|---|---|---|---|
| Arrow/MBC(A117) | 라이브러리의 LoRA 하나 | key = SVD(A_iB_iᵀ)의 첫 right singular vector(Alg 2). token·층마다 abs(W_l h)로 top-k softmax 후 A·B를 선형 조합(§4.2). 학습·data 접근 불필요 | Phi-2(2.8B) 256과제 라이브러리, zero-shot 10과제 평균: uniform 64.8→Arrow 66.6(Table 1). 라이브러리가 10개면 이득 감소(§5.4). 같은 과제 expert가 ‖ABᵀv‖를 키우는 비율 1.000~1.016(App 10.1 Fig 5) = 신호가 작다 | 없음(≥2.8B) | 본문 일부 |
| CaLLM(A48) | adapter+prototype(adapter를 끈 backbone 마지막 층 평균 은닉) | reuse(d_min≤η)/create/repurpose, η_adapt = ½·min_{j≠i\*}(1−cos(p_i\*,p_j))(식 2~4). 한 번에 adapter 하나만 활성 | 풀 P=4가 P=8보다 최종 OMA 0.42 대 0.39(비단조, Fig 5). 라우팅 비용은 학습 FLOPs의 약 0.5%(App B.2) | 명시 없음(Gemma 3 계열, 크기 확인 못함) | 본문 일부 |
| CN-DPM(A58) | expert = (분류기+생성 모델) 쌍 | 책임도 ρ_k ∝ N_k·p(y∣x;φ_k)·p(x;φ_k), 새 후보 ρ_new ∝ α·p(y∣x;φ_0)p(x;φ_0)(식 8). 새 후보는 단기 기억 STM에 모았다가 sleep phase에서 새 expert 학습(Alg 1) | α 민감: log α −600 → expert 3.2개 acc 54.0, −400 → 5.0개 93.2, +80 → 14.4개 93.5(Table 10) | 있음(MNIST·CIFAR 소형 MLP·ResNet. 언어 모델 아님) | 본문 일부 |
| CDM router(A106) | 외부 embedding top-K → 학습된 internal router(2층 MLP, 특징 = 유사도·1등과의 격차·첫 token 엔트로피·첫 token hidden 128차원, App C.5) | self-gating(§3.2): adapter를 켠 첫 token 분포의 엔트로피 H&lt;λ(≈4.0)면 유지, 아니면 base 복귀 | routing 정확도(Table 6·7, Qwen2.5-0.5B): 외부 top-1만 NarrativeQA 65.10%·SQuAD 73.70% → internal router(@3) 67.30%·76.90%. self-gating balanced acc 77.65\~79.00%(λ 3.75\~4.25, Fig 11·App F.2) | 있음: Table 2·6·7은 Qwen2.5-0.5B·7B. Fig 11의 backbone은 열람한 쪽에서 명시 없음 | 본문 일부 |

### 2.5 「추론 시 활성화되는 weight를 모은다」 충실도 평가 (내 판단. 문헌의 주장이 아니다)

평가 축: F1 = schema가 추론 중 활성화된 기존 weight의 부분집합을 가리키는가. F2 = schema 내용이 활성에서 만들어지는가. F3 = 분리·외부화할 수 있는 단위인가. F4 = 구조를 바꾸지 않고 pretrained 모델에 얹히는가.

| 계열(대표) | F1 활성 부분집합 | F2 활성에서 생성 | F3 분리·외부화 | F4 drop-in | 종합 충실도 |
|---|---|---|---|---|---|
| (가-1) gradient LoRA(BLK·CDM·PRAG) | 없음(새 파라미터) | 간접(gradient가 활성 경로를 흐름) | 높음 | 높음 | 낮음~중간 |
| (가-2) hypernetwork(D2L·GA) | 없음 | 중간\~높음(frozen LLM의 활성이 입력, D2L §3.2·GA Eq 1\~4) | 높음 | 낮음(hypernet 학습) | 중간 |
| (나-1) sparse slot(SMF) | 높음(접근된 slot) | 중간(접근 통계) | 낮음~중간 | 없음(memory-layer 필요) | 높음이나 구조 제약 |
| (나-2) key–value 편집(ROME·MEMIT) | 낮음(방향은 활성, 뉴런 집합이 아님) | 높음(key = 활성) | 낮음(Δ를 따로 보관하면 가능) | 높음 | 중간~높음 |
| (나-2') MEMOIR·KN | 높음(활성 열·뉴런) | 높음 | 중간 | 중간(residual memory 추가) | 높음 |
| (나-3) fast weight(FWP·IP-TTT) | 중간(활성 뉴런 z의 outer product) | 높음(ΔW = V̂ᵀZ) | 낮음~중간 | 중간(Conv1D·W_target 학습) | 높음 |
| 혼합 Locas | 중간(활성 상위 행 복제) | 중간 | 중간 | 높음(병렬 분기, 함수 보존) | 높음, drop-in |
| (다) expert·adapter 선택 | 낮음(라우팅이 활성, 블록은 새 파라미터) | 낮음 | 높음 | 중간 | 낮음~중간 |

해석(제안):

- 사용자 문장에는 두 읽기가 있다. (R-a) 추론 때 실제로 쓰인 weight 부분집합을 모은다. (R-b) 추론 때의 활성에서 weight 변화를 만든다. 어느 쪽인지 원문은 가르지 않는다.
- 어느 계열도 F1~F4를 모두 채우지 못한다. F1·F2(충실도)가 높은 계열은 F4(drop-in) 또는 소형 증거가 약하고, F3·F4가 높은 계열(가-1)은 F1이 없다.
- 그래서 v0는 두 층으로 나눈다. 주소와 지지 집합(R-a의 「모은 weight」)은 활성에서 직접 기록하고, 내용(변화량)은 검증된 gradient LoRA로 둔다.

### 2.6 (가)+(나) 혼합 후보 (모두 제안. 근거와 위험을 함께 적는다)

| 후보 | 정의 | 근거(위치) | 위험·한계 | v0에서의 처리 |
|---|---|---|---|---|
| H1 활성 주소 + LoRA 내용 | key = adapter를 끈 forward의 평균 은닉(중심화·정규화). 지지 집합 U_c = 층별 평균 abs(활성) 상위 k 뉴런(k=64/1536 ≈ 4%)의 index. 내용 = 전층 W_down rank-8 LoRA | 평균 은닉 key: CaLLM §3.2. 활성 마스크 key: MEMOIR Eq 3~4, SMF §4. 내용: BLK·CDM·PRAG | UPP: 「같은 영역·다른 내용」에서 embedding 거리 약함. 마스크 겹침은 k가 크면 지문 구분 불가(MEMOIR Fig 6) | v0 기본. 지지 집합은 index 2byte×30층×64개 ≈ 3.8KB(어림)라 거의 공짜 |
| H2 활성 뉴런 한정 LoRA | LoRA의 A(입력 쪽)를 지지 집합 뉴런의 열로만 구성(rank r × (지지 집합 크기)), B는 전 출력 | Locas §2.4(활성 상위 행 복제), MEMOIR(마스크 열), SMF(희소 지지) | 선택 자체의 이득은 작다(Locas Table 2: Top-K 19.04 대 랜덤 복제 19.06). 새 문맥의 뉴런이 지지 집합 밖이면 표현 불가 | spike S1b에서 H1과 같은 byte로 비교. 기본 아님 |
| H3 활성 outer-product 쓰기(delta rule) | ΔW_down[:,S] += η(v̂ − W_down[:,S]·z_S)·z_Sᵀ, S = 활성 상위 뉴런. 오차 보정 쓰기 | FWP Eq 24, TTT-EC §4.4, IP-TTT Eq 1·5, MEMIT Eq 14 | v̂(쓰기 목표)를 만들 학습된 투영이 필요하거나(IP-TTT: Conv1D·W_target 연속 학습, 필요 token 수는 열람 범위에서 확인 못함) v\*를 gradient로 최적화해야 한다(MEMIT: z_i 하나 ≈ 2.4초, GPT-J, 내 계산 6.54h/10,000). <1B 소형 drop-in 보고 없음 | 대안 B(§9의 C8-5)로 둔다 |
| H4 KV prefix 변형 | 단위를 LoRA 대신 학습 prefix로 | Cartridges §5.3(MMLU 보존), Fig 7(조합) | 3B 이상 보고. prefix가 context 길이를 쓴다 | 대안 D로만 기록 |

### 2.7 C1 결론 (제안)

- v0 schema = (id, key, 지지 집합, label, LoRA A·B 층별 텐서, 통계 μ·σ, 쓰기 횟수, 시계, 계보, 해시). LoRA가 byte의 대부분이다.
- 한 번에 schema 하나만 올린다. 여럿을 합산하거나 병합하지 않는다. 근거: 합산 붕괴(D2L-A Table 10), 병합 손실(LM Table 3). 합성(composition)은 P2 이후의 열린 항목이다.
- 내리기·올리기는 텐서를 복사하고 합치지 않는다(merge·unmerge 안 함). 그래야 보장 (8)이 bit 단위로 성립한다. 근거 없는 제안이 아니라 보장 (8)의 직접 귀결이다.

## 3. C2. online update(조절)의 실현

### 3.1 질문과 답 (문헌의 주장)

- 질문: gradient 몇 step으로 사실을 넣으면 질문에 쓸 수 있게 되는가.
- 문장 그대로 쓰면 외우기만 하고 질문으로 일반화가 약하다. 바꿔 쓰기·QA·implication으로 보강하면 크게 오른다. 보강 data를 큰 모델이 만든 경우의 효과가 가장 크다. 소형 모델이 스스로 만든 보강이 통하는지는 찾지 못했다.

### 3.2 근거표

| 근거 | 설정과 결과 | 위치 | 모델 크기 | 수준 |
|---|---|---|---|---|
| SEAL(A45) | Qwen2.5-7B, SQuAD passage를 학습한 뒤 context 없이 질문. base 32.7%, passage 원문만 33.5%(+0.8p), +자기 생성 implication 39.7%, +GPT-4.1 합성 46.3%, SEAL(RL 2회) 47.0%. 연속 passage n=200: 36.0/50.6/59.4/58.2, n=2067: 31.2/43.4/49.2/46.4 | §3.2·§4.2 Table 2 | 7B. <1B 없음 | 본문 일부 |
| SEAL(A45) | Llama-3.2-1B-Instruct, ARC 소집합 8과제: ICL 0%, TTT+self-edit(RL 전) 20%, SEAL 72.5%, oracle TTT 100% | §4.1 Table 1 | 1B(소규모 curated) | 본문 일부 |
| SEAL(A45) | 연속 self-edit에서 이전 passage 성능이 떨어진다(유지 장치 없음) | §5 Fig 6 | 7B | 본문 일부 |
| Physics of LM 3.1(A113) | 합성 전기 100k명. 문장 그대로 한 번(bioS single): QA 평균 9.7%. 다양화(문장 순서 섞기·같은 정보 다른 문장·전체 이름) 후 multi5+permute 96.6%(permute5 70.0, multi2 41.1). 증강하면 속성이 이름 token의 hidden에 선형으로 저장된다 | Fig 2·3·5·7 | GPT2-small급 처음부터 학습 → <1B 있음. 단 사전학습 단계의 증강 효과이고 test-time 갱신이 아니다 | 본문 일부 |
| Cartridges(A66) | next-token으로 학습한 cartridge는 코퍼스를 거의 완벽히 외우나(KV cache 대비 107배 작음) 다양한 질의로 일반화하지 못한다. SELF-STUDY(합성 대화+context distillation)는 ICL과 같은 품질에서 메모리 38.6배↓, 처리량 26.4배↑ | Fig 3 | 3B·8B | 본문 일부 |
| PRAG(A109) | 문서당 재작성 1회+QA 3개를 같은 LLM이 만들고 LoRA에 학습. QA 생성이 재작성보다 중요, 둘 다 있을 때 최고 | §3.2.1, Fig 3 | LLaMA-3.2-1B-Instruct 이상 | 본문 일부 |
| BLK(A102) | 합성 형식 QA·Summary·Rewrite가 raw text보다 크게 우수: PaperQA(LLM judge) Llama-3.1-8B Original 3.187 → QA40 5.893 → 혼합 6.822. Qwen3 크기별 0.6B 3.51, 1.7B 4.32, 4B 4.58, 8B 4.65, 14B 5.12. 합성 data 생성기 품질(GPT-4.1 > Llama-3.1-8B)이 그대로 전이 | §5 Q4~Q5 Table 1, Q6 Fig 5, Q7 | 0.6B 있음(gradient LoRA), 생성기는 큰 모델 | 본문 일부 |
| IP-TTT(S222) | LM-aligned(다음 token) 목표는 정답 logit을 올리고 다른 logit은 거의 안 바꾼다. 재구성 목표는 정답 logit에 효과가 무시할 만하다 | §3.3 Thm 1 | 4B~ | 본문 일부 |
| Select-TTT(S223) | 무관한 chunk에 쓰기를 키우면 오히려 하락(33.4→29.6), 정답 chunk는 37.8 | §3 Fig 1 | 8B | 본문 일부 |
| TNN(A114) | 질의마다 임베딩 이웃 20~50개를 이웃당 gradient 1회(가까운 것부터), 끝나면 원상 복구. GPT-2 117M: 이웃 50개로 Pile bits-per-byte 82%(−18%). GPT-2-large 774M 80%, GPT-Neo 1.3B 96% | §4, Fig 2·5·6, Table 1 | 117M·774M 있음. 시험은 perplexity 중심, QA 아님 | 본문 일부 |
| MEND(A116) | 사전 meta-학습한 편집기로 편집 1회 = forward+backward 1회. BART-base 139M zsRE ES 0.98, distilGPT-2 82M ES 0.86. 일반 fine-tuning은 소형일수록 과적합(distilGPT-2 ES 0.29, DD 0.938) | Table 4 | <1B 있음 | 본문 일부 |
| GA(A115)·D2L(A101) | forward만으로 갱신량을 만든다. 정보 손실이 있다(GA MSC F1 40.2 대 prompting 66.0, D2L은 SQuAD에서 ICL 대비 82.5%) | GA Table 1, D2L §5.1.1 | ≥2B | 본문 일부 |
| TTT-EC(S224) | 같은 key에 새 값을 쓸 때 delta rule만 이전 값을 지운다. 필요한 쓰기 횟수 ∝ 1/η(Eq 12) | §4.4 | 760M(처음부터 학습) | 본문 일부 |

### 3.3 방법별 정리

| 방법 | 질문 일반화 | <1B 보고 | 비고 |
|---|---|---|---|
| 원문 그대로 next-token gradient | 약함(SEAL +0.8p, P31 9.7%, Cartridges Fig 3) | 있음(P31, 사전학습 시점) | 암기는 된다 |
| 규칙 증강(문장 순서 섞기·다중 표면·전체 이름 치환) | 큼(P31 70.0~96.6%) | 있음(사전학습 시점만). test-time 쓰기에서의 효과는 찾지 못함 | 질문 형식을 몰라도 쓸 수 있는 일반 증강이다 |
| 모델 자기 생성 증강(QA·implication·재작성) | 큼(SEAL 39.7%, PRAG, BLK 5.9~6.8) | 0.6B에서 약함(BLK Q6 3.51). 1B 미만 자기 생성은 찾지 못함 | 생성기 품질이 전이(BLK Q7) |
| 바깥 RL로 증강 학습(SEAL) | 최고(47.0%, 1B ARC 72.5%) | 1B 소규모만 | 한 라운드 2×H100 약 6시간(App B.5, 어림: 6h×3600/750 ≈ 29초/inner loop) |
| meta-learning 편집기(MEND) | 높음(ES 0.86~0.98) | 있음 | implication·locality는 약하게 평가 |
| forward 1회(D2L·GA·T2L·IP-TTT) | ICL 대비 82.5%(D2L)~정보 손실(GA) | 없음 | 메타학습 큼 |
| 닫힌형 rank-one(ROME·MEMIT) | 높음(MEMIT paraphrase 88.6) | 편집 평가 ≥1.5B | (s,r,o) 사실만 |

### 3.4 갱신 한 번의 계산량·메모리 (어림)

- 식: F = N_p × 2·N_eff (조각 N_p token의 forward FLOPs), N_eff = N_body + 0.2·N_emb(base-env-compute.md E3-3과 같은 정의). 기반을 고정하고 입력 gradient만 통과시키는 쓰기 step ≈ 2F.
- 내 계산(어림): 135M은 N_body 106.2M, N_emb 28.3M → 2·N_eff = 0.224 GFLOP/token. 360M은 314.6M, 47.2M → 0.648 GFLOP/token. 다른 조사(base-env-compute.md)의 LoRA 학습 GFLOP/token(0.47, 1.36)과 정합한다(step ≈ 2F).
- 처리량은 다른 조사(base-env-compute.md)의 「근거 없는 어림」을 빌린다: 노트북 유효 TFLOPS(낮게/기준/높게) 135M = 8/15/25, 360M = 12/22/35. host는 prefill 유효 0.3~0.5 TFLOPS(base-env-compute.md E4).

| 모델 | 조각 N_p | F | step ≈ 2F | 노트북 GPU (낮게/기준/높게) | host CPU (0.4 TFLOPS) |
|---|---|---|---|---|---|
| 135M | 256 | 57.3 GFLOP | 114.7 GFLOP | 14.3 / 7.6 / 4.6 ms | 0.29 s |
| 360M | 256 | 165.9 GFLOP | 331.8 GFLOP | 27.7 / 15.1 / 9.5 ms | 0.83 s |

- 메모리: base-env-compute.md E3-2의 LoRA r=16(7행렬) 마이크로 배치 1, 길이 1K token에서 135M 2.3GB(checkpointing 1.7GB), 360M 3.3GB(2.2GB)로 12GB 안이다. 내 v0 쓰기 대상(전층 down-proj rank-8)의 optimizer 상태는 0.5M×16B ≈ 8MB(135M, 어림)다.
- 문헌 값: TempLoRA 7B에서 1K token 갱신 1.67~14초(Table 5), ROME ≈ 4초/edit·MEMIT z 계산 6.54시간/10,000(GPT-J), KN 13.3초/사실(BERT-base, V100), PRAG 문서 1개 ≈ 12|d| 디코딩 token 상당, Locas 1.4배 시간(0.6B).

### 3.5 설계 함의 (제안)

- (a) 쓰기 손실은 조각 token의 next-token CE로 하고(IP-TTT Thm 1), 증강 변형을 같은 손실로 더한다.
- (b) 쓸 token을 고르는 규칙(놀람이 큰 token에 가중)은 EM-LLM의 surprise 경계·Select-TTT의 query-CE 배수와 같은 계열이다. 근거 없는 제안: P1은 전 token 균일을 기본으로 하고 S1에서 비교한다.
- (c) step·lr 상한과 벡터별 norm clip을 둔다(Locas §2.4). epoch 과다는 파국이다(TempLoRA Fig 2).
- (d) 갱신 직후 probe로 rollback한다. Janus(§3)의 「trigger+비교 게이트」에서 온 유추이고 Janus는 텍스트 메모리 대상이라 weight에는 근거 없는 이식이다.
- (e) 정정(나중 정보가 앞 정보를 고침): next-token CE의 gradient는 예측과 정답의 차이에서 나오므로 오차 보정형이다(내 해석. LM head 쪽 선형층에서는 (예측−정답)·hᵀ이고 중간 층 LoRA는 그 오차가 역전파된 것이다). 그러나 이전 값을 지우는 쓰기 횟수는 step이 작을수록 ∝ 1/η로 늘어난다(TTT-EC Eq 12). 그래서 S1에서 정정 시험(step 수별 교체율)을 함께 잰다.
- (f) 증강의 출처가 결정 사항이다(§12 D-RC-2). 규칙 증강, 소형 모델의 자기 생성(근거상 ≥1.7B), 바깥 큰 모델 중 하나다. 바깥 큰 모델은 학습자가 소형 모델 하나로 끝나지 않아 ctx-full 등 대조군과 불공정하다(제안). 어느 쪽이든 Transformer 군에도 같은 증강 예산을 장부에 적어야 한다.
- (g) 소형 기반의 선행 지식은 약하다. SmolLM2-135M의 TriviaQA는 4.1%다(모델 카드, 공개 페이지). 따라서 nonce 개체 실험은 사전 지식 간섭이 거의 없는 「새 연상 쓰기」 시험이고, Override Gap(OG Fig 4: prior가 가장 강한 사분위에서 정확도 16.3%, 가장 약한 사분위 65.3%) 같은 「강한 prior 덮어쓰기」 시험은 아니다. 이것은 내 해석이다.

## 4. C3. schema 찾기(인출)와 context switch의 신호

### 4.1 요약

- 신호는 둘이다: 「익숙함」(맞는 schema를 찾았는가)과 「더할 정보」(올린 뒤 아직 남는 오차). 선례는 많지만 대부분 ≥0.5B이고, embedding 거리에는 알려진 실패 모드가 있다(UPP Table 2).
- v0는 cosine으로 후보를 뽑고 올려서 NLL로 검증한다. 놀람이 너무 클 때는 조절이 아니라 형성으로 보내는 상한을 확장(E1)으로 둔다.

### 4.2 context 서명(key) 만드는 방법

| 번호 | 방법 | 선례(위치) | 추가 비용 | 알려진 약점 |
|---|---|---|---|---|
| K1 | adapter를 끈 마지막 층의 유효 token 평균 은닉 | CaLLM §3.2 식 2 | 0(기반 NLL forward와 공유) | 같은 영역·다른 내용(UPP Table 2) |
| K2 | 중심화·정규화한 평균 은닉(중간 층 포함 가능) | MEMOIR §3(무관 prompt 100개 평균을 빼서 centered) | 0 | 「평균 은닉이 한쪽으로 쏠린다」는 일반 주장은 이번에 확인하지 못함(미확인) |
| K3 | 활성 마스크 해시(TopHash) | MEMOIR Eq 3~4, R_match≥τ | Hamming 검색 | k가 크면 지문 구분 불가, 작으면 용량 부족(Fig 6) |
| K4 | 특정 token 위치의 FFN 활성(마지막 subject token) | ROME §3.1 Step 1, MEMIT Eq 19 | 0 | cue token을 알아야 한다. 관측 형식에 context cue span이 있어야 한다(다른 조사(data-spec.md)에 요청, §12 D-RC-6) |
| K5 | 외부 embedding(Qwen3-Embedding-0.6B, BGE) | CDM §3.3, BLK Q9 | 별도 모델 forward | 장부에 별도 비용. BGE routing 4.94 < 완전 routing 5.92 |
| K6 | 학습된 router FFN | CDM §3.3 | 학습 | 학습 필요 |
| K7 | weight에서 만든 prototype(LoRA SVD) | Arrow Alg 2 | 0(data 불필요) | 신호가 작다(비율 1.000~1.016, App 10.1 Fig 5). gradient 학습 LoRA에서는 검증 안 됨 |
| K8 | expert의 likelihood p(x∣expert) | CN-DPM 식 8 | expert마다 forward | LM에서는 NLL로 대체 가능(근거 없는 제안. CN-DPM은 VAE를 썼다) |

- 제안: v0 key는 K1(중심화 포함)과 K3 계열의 지지 집합(H1의 U_c)을 둘 다 저장한다. K4는 데이터에 cue span이 있을 때의 변형이다. S2에서 {K1, K2, K3, K4}의 분리도를 비교한다.

### 4.3 가장 가까운 schema 찾기

- 선형 탐색이면 충분하다: M=10^4, d=576에서 M·d ≈ 5.8M MAC(어림)이라 forward 한 번에 비해 무시할 수 있다. 순위와 margin(best−second)을 trace에 남긴다.
- 후보를 likelihood로 재검증하는 근거: Select-TTT Table 4에서 chunk 4096의 Hit@3은 query-CE .519, cosine .308, cross-encoder .334다(8B·4B). 1B 미만 보고는 찾지 못했다(근거 없는 이식). v0는 cosine 상위 k_c=3을 올려서 NLL로 다시 고른다.

### 4.4 두 신호의 선례

| 신호 | 선례 | 위치·값 | 모델 크기 | 수준 |
|---|---|---|---|---|
| 익숙함: 평균 은닉 cosine+적응 임계 | CaLLM | 식 2~4 | 명시 없음 | 본문 일부 |
| 익숙함: 활성 마스크 겹침 R_match | MEMOIR | Eq 4, Fig 4(편집/바꿔 쓴 문장/무관 문장의 R_match 분포가 서로 다른 봉우리) | 7~8B | 본문 일부 |
| 익숙함: 책임도 | CN-DPM | 식 8 | 소형 비전 | 본문 일부 |
| 익숙함: Mahalanobis·kNN | UPP | §3.1, Table 2·11 | RoBERTa-base 125M | 본문 일부 |
| 익숙함: match M_J≥ρ (vigilance) | ART | 서베이 §2 Alg 1, 식 7·19 | 비 LM | 본문 일부(서베이) |
| 익숙함: query-CE | Select-TTT | §4, Table 4 | 8B·4B | 본문 일부 |
| 익숙함: 공명(resonance) | SLIMM | p.213~216 | 신경과학 | 본문 일부 |
| 더할 정보: surprise 경계 −log P > μ+γσ (γ=1) | EM-LLM | §3.2 식 1, App D.1 | 7B~ | 본문 일부 |
| 더할 정보: 올린 뒤 query-CE로 쓰기 배수 | Select-TTT | Eq 6 | 4B~ | 본문 일부 |
| 더할 정보(신뢰 판단): adapter를 켠 첫 token 엔트로피 | CDM self-gating | §3.2, Fig 11(λ 3.75\~4.25에서 balanced acc 77.65\~79.00%) | Table 2는 0.5B·7B. Fig 11의 backbone은 명시 없음 | 본문 일부 |
| 더할 정보(신뢰 판단): base에 20-token probe, 불확실 표현 8개 | OG CA | §5.2, Table 9(질의 시간 1.34~2.73배) | 2B~ | 본문 일부 |
| 갱신 채택 게이트: momentum trigger + coverage·boundary·fresh 비교 | Janus | 식 3~6·10·11 | 8B, 텍스트 메모리 | 본문 일부 |
| 비단조 오차: 작은 오차→조금 수정, 중간→크게 수정, 큰 오차→새 원인 | Gershman 2017 | Fig 3 | 인지 모델 | 본문 일부 |

### 4.5 분포 밖·새로움 탐지 선례 (UPP, RoBERTa-base 125M, Table 2)

- 도메인이 다르면 사전학습 모델의 Mahalanobis가 거의 완벽하다(FPR95 0.000, AUROC 1.000). 배경 이동(IMDB→SST-2)도 AUROC 0.996, FPR95 0.004다.
- 같은 domain·다른 class(NewsCategory)에서는 사전학습 모델이 최악이다(Maha AUROC 0.550, FPR95 0.939. kNN 0.816/0.845). fine-tuning하면 0.877~0.925로 오른다.
- 함의(내 해석): 이 계획의 「새 context」가 「같은 world의 다른 조건」이면 embedding 거리만으로 못 가를 위험이 크다. 그래서 v0는 NLL 검증을 둔다. 직접 측정은 S2다.

### 4.6 임계값을 정하는 방법

| 방법 | 설명 | 선례 | 장단 |
|---|---|---|---|
| dev 보정 | 생성기의 정답 경우 label로 ROC·격자 탐색 후 고정 | 이 계획의 roadmap T20 | 간단. 생성기 분포에 의존. test에서는 고정 |
| 적응 임계 | η = ½·min inter-prototype distance, prototype 1개면 0.1 | CaLLM 식 4 | 무파라미터에 가깝다 |
| 이동 통계 | μ+γσ(γ=1) | EM-LLM 식 1, App D.1 | 모델 5종 중 대부분 γ=1이 최선 |
| concentration α | 새 후보의 사전 | CN-DPM Table 10 | α에 민감: log α −600→expert 3.2개 acc 54.0, −400→5.0개 93.2, +80→14.4개 93.5 |
| vigilance ρ | 군집 수 대신 ρ를 고른다 | ART 서베이 §2 | 「군집 수 선택을 ρ 선택으로 바꾼 것」이다. ρ가 낮으면 일반화 |
| 분포 가정 | class-conditional Mahalanobis | UPP §3.1 | 가우시안 가정 |

### 4.7 잘못 올렸을 때의 피해

| 증거 | 설정 | 피해 | 위치 | 크기 |
|---|---|---|---|---|
| BLK | 임베딩(BGE) routing vs 완전 routing vs 단일 LoRA(PaperQA judge) | 4.94 < 5.24 < 5.92: 오라우팅이 모듈화 이득을 지우고 단일보다 나빠진다 | Q9, Fig 6 | 8B |
| CDM | 관련 없는 adapter를 항상 켠 CommonsenseQA | 47.80→37.30(−10.5pp, 0.5B), 85.18→72.40(7B). self-gating 뒤 45.62/79.44. 누적형(마지막 adapter)은 19.5~20.6%로 무너진다 | Table 2 | 0.5B·7B |
| CDM | routing 오류의 빈도: 외부 embedding top-1 정확도 | NarrativeQA 65.10%, SQuAD 73.70%(0.5B). 학습된 router(@3)로 67.30%·76.90%. 즉 top-1의 23~35%가 틀린 schema다 | Table 6·7, App F.1 | 0.5B·7B |
| D2L-A | 관련 없는 문서 adapter가 합산됨 | K 증가에 따라 붕괴(F1 .755→.026, K=1→16) | Table 10 | 2B·4B |
| Select-TTT | 무관 chunk에 쓰기 | 33.4→29.6 | Fig 1 | 8B |
| OG | 강한 prior와 충돌하는 쓰기 | prior 최강 사분위 정확도 16.3% | Fig 4·Table 18 | 2B |

- 완화책(제안): (1) 첫 token 엔트로피 self-gating으로 base 복귀, (2) 후보 NLL 검증, (3) 쓰기 뒤 probe rollback, (4) 한 번에 schema 하나만 올림, (5) 비용을 키우지 않는 한 gating 판정을 trace에 남김.

### 4.8 학습 없는 세 경우 규칙 v0 (제안)

입력 종류를 둘로 나눈다. 관측 조각은 쓰기가 가능하고 질문은 쓰기가 없다.

```
[관측 조각 x (N token)]
 0) 기반 forward(slot 비움). 평균 은닉 h̄(중심화·정규화), 층별 평균 |FFN 활성| 상위 k 뉴런의 지지 집합 U, token별 NLL ℓ0_t를 얻는다. 서명과 기반 NLL을 겸하므로 forward 하나다.
 1) 후보: c_j = cos(h̄, key_j) 상위 k_c=3개. f = max_j c_j.
 2) 후보 j마다 slot에 올려 forward한다. ℓj_t, g_{j,t} = ℓ0_t − ℓj_t.
    G_j = mean_t g_{j,t}   (이 schema가 조각을 더 잘 예측하게 하는 정도 = 설명 이득)
    E_j = q90_t(ℓj_t)      (올린 뒤에도 남는 큰 오차 = 잔여 놀람)
    z_j = (E_j − μ_j)/σ_j  (그 schema가 과거에 받아들인 조각들의 통계 대비)
 3) j* = argmax_j G_j.
 4) 판정
    형성(formation): f < τ_f 또는 G_{j*} < τ_G
    동화(assimilation): 형성이 아니고 z_{j*} ≤ τ_z
    조절(accommodation): 그 밖
    확장 E1: 조절 후보 중 z_{j*} > τ_cap 이고 f < τ_f2이면 형성으로 보낸다(놀람이 너무 크고 정합이 중간 이하면 새 context로 본다).
 5) 행동
    동화: 쓰기 0.
    조절: 올린 schema만 n_a step 쓴다. 쓰기 배수 λ = clip(z_{j*}/z_ref, 0.25, 1)(z_ref = dev에서 조절로 판정된 입력의 z 중앙값, 근거 없는 제안). 쓰기 뒤 probe 게이트, 실패 시 rollback.
    형성: 가장 가까운 schema(j*)를 임시로 올려 r=2로 추정하고 세 요소 응답을 낸다. 조각은 버퍼에 보관한다. 사용자 답이 오거나 버퍼에 m개(제안 m=3)가 모이면 새 schema를 만든다.
 6) 기록: 경우, f, G, E, z, 올린 schema id, 후보 순위·margin, 임계값 버전, FLOPs.
```

[질문 q]

후보 top-k_c를 각각 올려 짧은 답(≤16 token)을 greedy로 만들고, 평균 token log-prob(또는 첫 token 엔트로피)이 가장 좋은 schema의 답을 채택한다. 모든 후보가 임계 밖이면 형성(되묻기)이다. 근거: CDM §3.2, OG §5.2, BAG §3. 쓰기는 하지 않는다.

- 근거와 구분: 후보 → 올림 → NLL 검증의 순서와 두 신호는 roadmap T20과 CaLLM·CN-DPM·Select-TTT의 합성이다(제안). q90과 G·E의 정확한 정의, λ 식, τ_cap은 근거 없는 제안이다. 전부 dev에서만 정하고 test 전에 봉인한다.
- 임계값: 핵심은 τ_f, τ_G, τ_z 세 개다. roadmap T20은 「두 신호의 임계값」이라고 했고 여기서는 정합 신호가 두 값(f, G)이라 임계값이 셋이다. 허용 여부가 결정 D-RC-3이다.
- 보정: dev에서 생성기의 정답 경우 label로 macro-F1 또는 Composite Risk(§5.4)를 최소화하는 격자 탐색을 하고 test에서는 고정한다. evaluator 전용 label은 test에서 learner에 노출하지 않는다(보장 7).
- 초기 통계: 새 schema의 μ·σ는 생성 때 버퍼 조각의 E_j 분포로 정하고, 조각이 n_min(제안 5개) 미만이면 전역 기본값을 쓴다.
- 「판정이 관측 state에만 근거한다」는 검사: 모든 입력이 forward 값과 store 값이다. 통과해야 하는 조건이며 이 규칙은 만족한다.

### 4.9 소형 모델 보고 요약 (C3)

- <1B 직접 근거: CDM(Qwen2.5-0.5B: gating·routing 정확도·항상 켠 피해), UPP(RoBERTa-base 125M, encoder 분류), CN-DPM(소형 비전).
- 나머지(CaLLM 크기 명시 없음, MEMOIR 7\~8B, Select-TTT 4\~8B, EM-LLM 7B\~, Janus 8B)는 ≥3B이거나 크기를 확인하지 못했다. 이 신호들이 135M\~360M에서 같은 분리도를 내는지는 찾지 못했다. S2·S5가 확인한다.

## 5. C4. 「잘 모른다」와 되묻기

### 5.1 요약

- 모름 선언·되묻기를 다룬 연구는 많지만 1B 미만 보고를 찾지 못했다(최소 모델이 Granite-3.3-2B).
- 소형·중형 모델은 스스로 모른다고 하지 않는 편이다. 기본 생성이 되묻기·기권을 하는 비율은 3%뿐이고(BAG §7), 「I don't know」 선택지를 거의 고르지 않으며 오답끼리 바꾼다(2G Finding 4). 그래서 묻는 결정은 외부 규칙이 하는 쪽이 안전하다(제안).

### 5.2 문헌

| 논문 | 방법·지표 | 결과 | 위치 | 크기 | 수준 |
|---|---|---|---|---|---|
| GRAB(A119) | grammar-constrained JSON(decision answer/abstain, answer, confidence, reasoning)으로 형식 강제(§3.1). 같은 질문을 4조건(Q100 지지, Q50 일부 저하, Q0 근거 없음, QC 그럴듯하지만 틀린 근거)으로 제시. 지표 HwSA(기권해야 할 때 답한 비율), FAC(답해야 할 때 기권한 비율), AURC, ECE(§3.5) | Q0에서 HwSA ≤1%, QC에서 13.6%~74.3%. QC에서 답한 2,350건 중 59.6%가 심은 오답을 따라 하고 36.2% 환각, 4.3%만 정답(Table 3). CoT는 거의 무이득. 두 번째 closed-book 대조(P3)는 QC 답을 13.3%로 낮추나 FAC@Q100이 0→49.8%로 폭증(Table 2). 결론: prompt 기권은 「충분성 검사」이지 「정합성(충돌) 검사」가 아니다 | §3~7 | Phi-4-mini 3.8B, Llama-3.1-8B, Qwen2.5-7B | 본문 일부 |
| 2G(A120) Second Guess | 같은 객관식을 두 번(원래 선택지/「I don't know」 5번째 선택지 추가) 풀어 답이 바뀌면 기권(식 1). Composite Risk = (N_incorrect + N_correct_but_abstained)/N(§3.2.4) | 평균 Composite Risk 40.25→29.44(Table 1). entropy threshold 34.69~36.56, self-evaluation 32.56. Finding 4: IDK를 거의 고르지 않고 오답끼리 바꿈. Finding 3: 기본 정확도가 낮을수록 이득이 크다(y=−0.47x+38.97) | §1~6, Table 1·4·11 | 2B~8B(Granite-3.3-2B, Qwen3-4B, Mistral-7B, Llama-3.1-8B) | 본문 일부 |
| BAG(A121) | 질문마다 K=10 샘플의 belief state를 prompt에 넣고 DIRECT_ANSWER/CLARIFICATION_QUESTION/ABSTAIN 중 전략을 고르게 함(§3). 전략 부분집합별 기본 정확도로 라우팅 품질을 잼 | 기본 생성은 3%만 되묻기·기권(§7). Qwen3-14B(BAG) acc(D)=68.5, acc(A)=12.2, acc(C)=16.5, clarify 부분집합의 모호 질문 비율 53.5~76.7%(Table 2). clarify와 abstain의 분리는 어렵다(§6). 비용 K 샘플+추가 prompt 1회(§6.3) | §3\~8, App A\~D | OLMo2 7B/13B, OLMo3 7B, Qwen3 8B/14B | 본문 일부 |
| OG(A105) CA | base 모델에 20-token probe를 먼저 던져 「don't know」 등 불확실 표현 8개가 있으면 표준 adapter, 아니면 강한 boost | 질의 시간 1.34~2.73배(Table 9) | §5.2 | Gemma-2B 등 | 본문 일부 |
| CDM(A106) self-gating | adapter를 켠 첫 token 분포 엔트로피 H&lt;λ(≈4.0)이면 유지, 아니면 base 복귀 | balanced acc 77.65~79.00%(Fig 11, App F.2). Table 2에서 CommonsenseQA 37.30%→45.62%(0.5B) | §3.2 | Table 2는 0.5B·7B. Fig 11의 backbone은 명시 없음 | 본문 일부 |

- 위 중 abstention 자체를 1B 미만에서 시험한 것은 없다. CDM self-gating은 adapter 신뢰 판단이다.

### 5.3 응답을 형식 틀로 만들고 내용만 모델이 채우는 방식의 타당성 (제안)

- 문헌 근거: GRAB는 grammar-constrained JSON으로 형식을 강제했다(3.8~8B). 형식 위반률은 열람한 쪽에서 명시 없음.
- 틀이 보장하는 것: 세 요소의 존재(roadmap 보장 (10)의 형식 검사). 틀이 보장하지 못하는 것: 내용의 타당성, 즉 ① 가장 비슷한 schema의 label이 실제로 가장 가까운가 ② 추정이 맞는가 ③ 질문이 사용자에게 유용한가.
- 소형 모델이 질문 문장을 자유 생성하면 품질이 낮을 가능성이 높다고 본다. 근거는 BLK Q6(0.6B 합성 품질이 약함)뿐이고 질문 생성을 직접 시험한 1B 미만 보고는 찾지 못했다.
- 그래서 틀(고정 문구)+slot(저장된 label·짧은 추정 답)으로 쓴다. label은 schema 생성 때 첫 조각의 cue span 또는 상위 salient token으로 저장한다(근거 없는 제안).
- 응답 틀:

  ```
  [표시] 「잘 모르겠습니다.」
  [추정] 「가장 비슷한 것은 <label_j*>이고, 그에 따르면 <짧은 답>일 것 같습니다.」
  [질문] 「<label_j*>와 관련된 내용인가요? 아니라면 어떤 내용인지 알려 주세요.」
  ```
- [질문]의 둘째 문장이 roadmap T20이 OPEN으로 둔 「학습할 기회의 요구」의 후보다.
- 흐름: 사용자 답 또는 추가 경험이 오면 새 schema를 만든다(D-57 추천안).

### 5.4 과도·부족을 재는 지표 (문헌 지표의 이식과 제안)

| 지표 | 정의 | 출처 |
|---|---|---|
| ask recall | P(되묻기 ∣ 정답 경우=형성) | GRAB 1−HwSA 대응 |
| HwSA 대응 | P(답함 ∣ 정답 경우=형성), 물었어야 할 때 답한 비율 | GRAB §3.5 |
| needless-ask rate | P(되묻기 ∣ 정답 경우≠형성) | GRAB FAC 대응 |
| ask precision | P(형성 ∣ 되묻기) | 제안 |
| Composite Risk | (틀린 답 수 + 맞게 답할 수 있었는데 되물은 수)/N | 2G §3.2.4 |
| AURC·ECE | 판정 점수를 confidence로 한 risk–coverage 곡선 아래 면적, 보정 오차 | GRAB §3.5 |
| 전략 부분집합 정확도 | 되묻기·직접 답 부분집합별 정확도, 모호 질문 비율 | BAG Table 2 |
| neighbor-label top-1/top-3 | label_j\*가 실제 이웃 schema인가(형식 검사가 못 보는 내용 타당성) | 제안 |
| 추정 정확도 | 형성 응답의 「추정」이 맞은 비율. mel-oracle·mel-noask와 비교 | 제안 |

- BAG §6: clarify와 abstain 구분이 어렵다. 이 계획은 되묻기 하나뿐이라 영향이 작다(제안).

## 6. C5. system 1/2 통합 추론

### 6.1 읽은 문헌 (모두 본문 일부 수준)

| 방법(번호) | 구성 | 필요한 학습량 | 얻은 것 | 깨진 것·한계 | <1B | 위치 |
|---|---|---|---|---|---|---|
| MoR(A09) | Llama 구조(SmolLM 설정), Middle-Cycle 공유(1+10+1 등), expert-choice(식 2.1)·token-choice(식 2.2) router. 처음부터 사전학습(135M·360M·730M·1.7B, FineWeb-Edu, 2K 문맥) | 사전학습 전체(16.5e18 FLOPs 등, 4×H100/A100). 기존 pretrained 변환은 범위 밖 | 360M급에서 vanilla와 동급~소폭 우세(Table 3: NLL 2.7511 대 2.7824, few-shot 43.1 대 42.3. Table 9 5e18: 2.9161 대 3.0097) | expert-choice의 인과성 위반→보조 loss·router(Table 2·4). token-choice는 불균형→balancing loss, Nr=3 NLL 2.9163/40.0(Table 3). 135M isoFLOP(Table 9, 16.5e18): vanilla 2.8432/42.15, MoR 2.9490/38.11 = MoR이 더 나쁘다 | 있음(135M·360M, 처음부터) | §2~4, Table 3·4·6·9 |
| MoD(A08) | block마다 router가 top-k(capacity 12.5%)만 attention+MLP를 거치고 나머지는 residual로 건너뜀. 한 block 건너 하나만 routing(Fig 3) | 처음부터 사전학습(60M\~3B). 인과성: BCE 보조 loss(영향 0.2\~0.3%) 또는 보조 MLP predictor(정확도 97\~99%)(§3.5) | 같은 FLOPs에서 loss 최대 1.5%↓ 또는 같은 loss에 forward FLOPs 50%↓(Fig 3·4) | 후속 token이 skip된 token을 attention으로 못 본다(§5). pretrained에 나중에 얹은 보고 없음 | 있음(60M~, 처음부터) | §3~5 |
| RR(A13) Retrofitted Recurrence | prelude/recurrent/coda+입구 선형 adapter. 사전학습 층에서 중간 층을 제거해 구성: TinyLlama (4,8,4) 약 700M(72.7%), OLMo-2-1B·Llama-3.2-1B (4,6,4) 87.5% | Poisson-lognormal 재귀 수(평균 4~32), 마지막 8반복만 backprop, curriculum, Muon. 수학 data 약 500억 token(Fig 5). healing 260억+본학습 260억 = 520억(§4.4) | GSM8K(재귀 32회) 52.0 대 비재귀 46.2. 일반 벤치는 healing 후 유지\~소폭 하락(MMLU 44.8 대 44.4\~45.1) | test 재귀 1회는 GSM8K 26.5(원본 45~46) = 재귀를 줄이면 크게 깨진다(Table 1). 층 제거라 기능 보존이 아니다. AdamW는 loss spike→NaN(Fig 4) | 없음(≥1B) | §3~5, App C·E |
| ETD(A14) | 층을 E(인코더)-T\*k(반복)-D(디코더)로 분할(OLMo-2 1B 16층 → 7-4\*k-5). 경계는 층간 평균 각도 변화 + Kneedle(§2.1) | mid-training 단계에 넣어 같은 data·hyper로 재학습(§3.1, 추가 data 없음). 비율 표기는 열람 범위에서 명확히 확인하지 못함 | GSM8K 44.05→56.56(k=5, +28.4%)(Table 2·3). 같은 FLOPs 비교: 전층 반복 25.0 < 2-12\*2-2 29.27 < ETD k=4 29.62(Table 4). ACT halting router는 일부 과제에서 고정 k=5보다 적은 반복으로 더 좋다(§5) | MATH는 k=3에서 6.22 최고, k=4·5에서 4.33으로 하락. TriviaQA·NQ는 −2~+3%(거의 불변) | 없음(1B, 7B~) | §1\~5, App D\~E |
| RRT(A15) Relaxed Recursive | 층을 2 block으로 묶어 loop+층별 depth-wise LoRA(SVD 초기화, rank 64~512) | SlimPajama uptraining 15B token(Gemma recursive 1B가 105B·300B token으로 사전학습한 TinyLlama·Pythia를 능가: 51.7% 대 38.2~, §3.4). rank-512 relaxed는 60B+KD로 원본 2B(3T)와 동급(58.4 대 58.6, §3.3). early-exit 학습은 추가 15B(Table 3, J.3) | 파라미터 공유로 크기 절감 | 모두 1B 이상에서 15~60B token | 없음 | §1~3.7, App J·K |
| TFL(A16) Training-Free Looped | 동결 checkpoint의 연속 mid-stack 창 [a,b]를 추론 시 K번 재적용(block mode), 층마다 K번(layer mode). pre-norm 층을 forward Euler 한 step으로 보고 damped sub-step | 학습 0. 창·K·감쇠 탐색 비용 20,000 H100-시간 | Table 6: Qwen3-0.6B-Base 16-task macro 47.87→48.43(+0.56), 1.7B-Base 55.60→56.11(+0.51), Qwen3-4B-Instruct MMLU-Pro +2.64 | KV를 loop 영역에도 써야 한다(cache=none은 파국: Qwen3-4B-Instruct MBPP 61.6→38.2, App G.2·N). 창이 크면 붕괴(Table 2: 1.7B n=6 −0.82, n=12 −0.63, 전체 28층 −27.73). 감쇠 없는 naive K=4: 0.6B-Instruct lambada ppl 13→1054, macro −10.21pp(App G.1). 지식형 객관식에서 이득 | 있음(0.6B) | §1~3, Table 2·3·6·7, App G·N·P |
| LayerSkip | layer dropout(깊은 층일수록 큰 확률)+공유 LM head early-exit loss. 추론 때 앞 E층만 돌리거나 self-speculative(1.34~2.16배) | 이어서 사전학습: Llama2 7B/13B 52B token, Llama3 8B 419B, Llama3.2 1B 839B(§5) | Table 2(Llama3.2 1B): 마지막 층 Wikipedia ppl 8.52→8.38 | 중간(8번째) 층 early-exit ppl이 baseline 2.18e5, LayerSkip 22.1. MMLU 31.2→24.8, GSM8K 5.84→3.79(마지막 층 정확도 하락). 학습 없이는 early-exit이 무용(§6.1) | 없음(1B~) | §4~8, Table 2 |
| ALM(A17) | 약 200M(12층, d768) 처음부터 학습, FineWeb-Edu 13.9B token. 층별 PonderNet halting(식 3~4), N_max 3/5/7+memory bank(+10M) | 처음부터 | math BPB 2.163→1.687(Loop-3, −22%), commonsense 0.477→0.501. 같은 FLOP의 36층: math 1.801, CS 0.523 = loop는 수학형, memory는 지식형 | loop 횟수는 CE loss가 약 3.27(±0.59) 아래일 때만 늘어난다(Fig 2, 언어 능력 임계) | 있음(200M, 처음부터) | §1~4, Table 1, App A |

### 6.2 「pretrained 소형 모델에 loop·depth 조절을 나중에 얹을 때」의 정리 (문헌 요약과 내 해석을 나눈다)

- (문헌) 학습량: 재귀·depth 개조는 모두 10^10 token 이상이다(RR 520억, RRT 150억\~600억, LayerSkip 520억\~8390억). 학습이 필요 없는 것은 TFL뿐이고 이득이 작다.
- (문헌) 이득은 수학·다단계 추론형에서 나온다(RR·ETD GSM8K, ALM math). 지식형은 거의 없다(ETD TriviaQA·NQ).
- (문헌) 깨지는 것: 재귀를 줄이면 품질이 깨진다(RR Table 1). 층을 지운 구조는 기능 보존이 아니다(RR §4.4). 학습 없는 중간 층 early exit은 파국이다(LayerSkip Table 2). 감쇠 없는 loop는 붕괴한다(TFL App G.1).
- (문헌) 소형: 135M에서 MoR이 vanilla보다 나쁘다(MoR Table 9). 학습 없는 loop는 0.6B에서 +0.5pp 수준이고 창 크기·위치에 민감하다(TFL Table 2·6).
- (내 해석) 이 계획의 P1 학습 예산(제안 10^7~10^8 token)은 문헌의 1% 이하다. 문헌이 보인 이득을 P1에서 기대할 수 없다. 과제 형태(회수·결합·정정·새 사례)도 대부분 지식·연상형이라 loop 이득이 불확실하다.

### 6.3 v0 계산량 배정 (제안)

원칙: 깊이를 줄이지 않는다. 학습 없는 조기 종료는 파국이기 때문이다. 어려운 경우에 계산을 더한다. 동화는 기반 그대로 한 번이다.

| 항목 | 동화 | 조절 | 형성 |
|---|---|---|---|
| loop r | 1 | 1 | 2: 감쇠 mid-window(w=3~4층, 위치는 S4가 정함) 재적용. 해로우면 1로 되돌림 |
| depth(건너뛰는 층은 모든 경우 0) | 전 층 1회 | 전 층 1회 | 전 층 + 창 w층 1회 더 |
| 후보 검증 forward k | 1 | 2 | 3(+ 응답 생성 forward) |
| 쓰기 step | 0 | n_a=3(상한 5) | n_f=10(새 schema 생성 때) |
| probe(rollback)용 짧은 forward | 0 | 4~8개 | 4~8개 |
| 되묻기 응답 | 아니오 | 아니오 | 예(세 요소) |
| 상대 계산량(F=조각 forward, N_p=256) | 2F | ≈10F | ≈24F |

- 식(어림): 동화 = 서명 forward 1F + 검증 1F = 2F. 조절 = 1F + 검증 2F + 쓰기 3×2F + probe(6개×32 token = 0.75F) = 9.75F ≈ 10F. 형성 = 1F + 검증 3F + 새 schema 쓰기 10×2F + loop 추가 (w/L)·F ≈ 0.13F(w=4, L=30) + 응답 디코딩(64 token = 0.25F) = 24.4F ≈ 24F.
- 순서는 구성상 성립한다(2F < 10F < 24F). 전제는 n_f ≥ n_a이고 검증 후보 수가 동화 ≤ 조절 ≤ 형성이다.
- 측정: ① 분석식 FLOPs를 장부에 적는다. ② 같은 입력의 wall time을 경우별로 잰다. ③ 경우별 평균·분위수와 부트스트랩으로 순서를 검정한다. ④ 동화 비율이 높은 스트림에서 평균 비용을 `mel-noswitch`(모든 입력이 조절 경로, ≈10F)와 비교한다.
- 이것은 「깊이가 적다」가 아니라 「계산을 더 쓰지 않는다」다. 사용자의 「depth도 적고」를 v0는 구현하지 않는다(§12 D-RC-4).

### 6.4 품질 약속 없이 「계산량의 순서가 지켜진다」만 보이는 최소안

- 필요한 것: (i) 경우별 FLOPs 장부, (ii) 판정이 실제 입력에 경우를 배정했다는 trace, (iii) 순서 검정, (iv) `mel-fixdepth`(모든 입력이 조절 경로 계산)와의 같은 입력 비교.
- 상한 문구: 「계산량이 경우 순서대로 배정되었다」까지만 쓴다. 「절감」 「빠른 판단」 「적응 계산」은 쓰지 않는다(roadmap P1 상한).
- 함께 보는 안전 점검: loop가 해롭지 않은가(S4). 감쇠 loop를 켠 r=2 경로의 PPL·소규모 QA가 r=1 대비 +1% 이내여야 형성 경로에 켠다(+1%는 근거 없는 제안). 아니면 r=1로 두고 계산 순서를 쓰기 step·검증 forward로만 만든다.

### 6.5 품질까지 보려면 더 필요한 것

- 같은 총 FLOPs의 대조: `mel-fixdepth`에 같은 평균 FLOPs를 쓰게 하고(판정 없이 임의 배정), 판정이 맞아서 얻는 이득과 단지 계산을 더 쓴 이득을 가른다.
- 학습된 loop·depth(MoR·MoD·RR·ETD식)와 문헌 규모의 학습량. 다른 조사(base-env-compute.md)의 처리량 어림(재귀 모듈 1차 근사 135M 16.8K token/s, 360M 8.5K token/s)으로 10^10 token은 약 165시간(135M)·327시간(360M)이다(어림: 10^10/16.8K, 10^10/8.5K 초). 노트북 단독으로는 현실적이지 않다.
- 학습된 판정(P3)과 경우별 깊이 격자(P2).
- 정직한 상한: 학습 없는 감쇠 loop의 이득은 0.6B 지식형 객관식에서 +0.5pp 정도다(TFL Table 6). P1에서 「품질 이득」을 기대하지 않는다.

## 7. C6. Sleep(공고화)의 설계 선택지 (Sleep 원문의 세부는 다른 조사(hope-sleep-sources.md)의 몫. 여기서는 그 바깥의 방법과 store와의 접합)

### 7.1 요약

- store에 쌓인 context별 변화량을 느린 가중치로 옮기는 방법은 크게 replay, 증류, 병합, 재귀적 접어 넣기다. 소형(<1B) 보고는 replay(LAMOL, GPT-2 small)와 병합·재시작(ReLoRA, 60M~350M 사전학습)에 있고, 증류(CDM 0.5B)는 adapter를 만드는 데 쓴 것이지 느린 가중치에 옮긴 것이 아니다.
- store를 지우지 않으면 지식이 두 곳에 있다. 이중 적용과 사본 불일치가 새 위험이다.

### 7.2 선택지 표

| 선택지 | 설명 | 근거(위치) | <1B | store와의 접합 | 위험 |
|---|---|---|---|---|---|
| S-a pseudo-sample replay | 모델이 이전 과제의 sample을 스스로 생성해 새 data와 섞어 학습 | LAMOL §3.2\~3.3·§5: GPT-2 small, γ=샘플링 비율. Table 3(3과제 순열 평균): 단순 fine-tune 39.3, EWC 47.0, MAS 41.6, GEM 42.8, LAMOL γ=0.2 79.7, multitask 81.5. 5과제 Table 4: LAMOL 0.2 73.1\~74.3, 실제 sample 0.2 76.0, multitask 76.6. 실제 sample 5%가 pseudo 20%보다 낫다(§5.3). 생성 sample에 「chaos」(task token과 무관한 sample)(Table 7). γ는 0.1\~0.3에서 포화(§5.5) | 있음(GPT-2 small) | 각 schema를 slot에 올려 그 schema가 낸 출력(질문·답·이어쓰기)을 pseudo-sample로 쓴다(제안) | 생성 품질. 긴 문단일수록 나쁨(§5.3) |
| S-b 교차(interleaved) replay | 새 경험을 다른 경험의 replay와 섞어 느린 쪽에 천천히 넣는다 | CLS 2016 p.6~7(해마 replay가 신피질 학습을 interleave) | 인지 모델 | 한 schema만 느린 쪽에 넣지 않고 여러 schema(+일반 텍스트 KL 항)를 섞어 한 번에 | 어떤 것과 섞을지는 열린 문제(CLS 2016 p.7) |
| S-c 증류 | schema를 올린 모델(teacher)의 출력에 느린 가중치(student)를 KL로 맞춘다 | CDM Eq 5, D2L Eq 3~4·App C.2 Table 6(KL 목표 대 NTP: SQuAD 0.819 대 0.763, swapped 0.385 대 0.235, 초기 체크포인트 50%), Cartridges §5.3(증류 대 NTP +8.6 chrF) | 있음(CDM 0.5B: adapter 생성용) | 질의는 schema에서 생성한 합성 질의. KL 대상은 일반 텍스트의 base 분포도 포함해 원능력 보존 | 합성 질의 품질(소형 자기 생성은 약함, BLK Q6) |
| S-d 병합 | 변화량을 느린 가중치에 더한다(W += s·AB) | ReLoRA(A125) §2·Alg 1: merge-and-reinit. optimizer 상태 99% pruning+jagged lr 없이는 발산/무이득(Table 6). 100 iter마다 합치면 오히려 나쁨(Table 5). 파인튜닝에서는 LoRA보다 낫지 않음(Table 8). LM Table 3(hypernet 생성 LoRA 기준, gradient 학습 LoRA는 확인 못함): 여러 adapter를 고정 rank 하나로 합치면 N=5에서 22.0~29.8 대 oracle 66.8 | 있음(ReLoRA 60M~350M) | 한 번에 한 schema씩 W에 더하면 그 schema는 손실이 없지만 간섭이 누적된다. CDM Table 1의 누적 붕괴(0.5B)가 경고 | 간섭 누적, optimizer 상태 처리 |
| S-e 재귀적 접어 넣기 | 과제 경계마다 현재 유효 weight를 SVD로 다시 분해: frozen residual+slow 주성분+새 fast adapter | ReCoLoRA Eq 10~12, Algorithm 1 | 없음(7~8B, GLUE 분류, 단일 저자 preprint) | 「fast를 비우고 slow에 접는다」는 모양이 Sleep과 같다. 과제 경계가 필요 | backbone 민감(Llama-3.1-8B에서 LoRA r64보다 낮음, §5.3) |
| S-f 라우팅 bank(공고화 없음) | 과제별 branch를 따로 두고 oracle로 고름 | ReCoLoRA TaskBank: final avg 0.8957, forgetting 0.0000(Table 3) | 없음 | Melete store가 이 구조(학습된 라우팅 포함)다. 공고화의 상한(ceiling)으로 쓴다 | oracle 가정, branch 수가 늘어남(§6.2) |

### 7.3 store를 지우지 않는 조건의 의미 (제안)

- 얻는 것: ① 삭제·되돌림(roadmap 보장 5: Sleep 이전 state 한정) ② 라우팅 상한 ③ 공고화 실패의 안전망.
- 새 위험: ① 이중 적용(느린 가중치가 이미 반영한 지식을 schema가 또 더함) ② 공고화 뒤 schema만 고치면 두 사본이 갈라짐 ③ 용량 증가(P4에서 압축).
- 제안: Sleep 뒤 각 항목에 consolidated_at(Sleep version)을 기록한다. 올릴 때 「올림 이득」(올린 NLL − 안 올린 NLL)이 임계 이하면 올리지 않는다. 공고화가 됐다면 판정이 자연스럽게 동화(올리기 불필요)가 되고 올리기 지연도 줄어든다. 근거 없는 제안이다.
- 측정:
  - ① 공고화율 R_c = (acc_항목제거 − acc_base)/(acc_올림_Sleep전 − acc_base). Sleep 뒤 store 항목을 제거해도 성능이 남는 정도다.
  - ② 이중 적용 검사: acc(Sleep 뒤+올림), acc(Sleep 뒤+안 올림), acc(Sleep 전+올림)을 비교한다. 올릴 때가 안 올릴 때보다 나빠지면 이중 적용이다.
  - ③ 비용: 비동기여도 총 장치 사용 비용을 장부에 적는다(roadmap T18).
  - ④ 대조: 같은 호출·계산 예산의 replay-only(T18)와 mel-nosleep.

### 7.4 원능력 보존을 재는 방법

| 지표 | 값·근거 | 해상도 판단(내 해석) |
|---|---|---|
| held-out 일반 텍스트 PPL | 전후 변화 | 높음 |
| KL(base‖model), token 평균 | 일반 텍스트에서 | 높음. Sleep·쓰기가 base 분포를 얼마나 옮겼는지 직접 본다 |
| HellaSwag·ARC·PIQA·OpenBookQA | SmolLM2-135M(8k) 카드: 42.1·43.9·68.4·34.6(공개 페이지). 변형(Instruct 등)은 수치가 다르다 | 보통. 1000문항 표준오차 ≈ √(0.45·0.55/1000) = 1.6pp(어림)이므로 짝지은 비교·3000문항 이상 권장 |
| MMLU(cloze) | 31.5(같은 카드). 우연 25%에 가까움 | 낮음. 변화를 못 본다 |
| TriviaQA·GSM8K | 4.1·1.4(같은 카드) | 바닥. 변화를 못 본다 |

- 문헌의 쓰임: Locas Table 4(MMLU 60.4→60.2 대 TempLoRA 59.8, 1.7B), CDM Table 2(CommonsenseQA), Cartridges §5.3(MMLU 54.7→54.3 대 LoRA 45.3), ReCoLoRA(AvgForget).
- 따라서 소형 기반에서는 MMLU·TriviaQA·GSM8K를 원능력 probe로 쓰지 않는 것이 낫다(내 판단). PPL·KL·상식 4종을 쓴다.

### 7.5 제안: Melete의 Sleep v0

- hope의 Sleep 절차(다른 조사(hope-sleep-sources.md)와 P1-T17이 정한다)를 그대로 쓰되 한 번에 한 schema를 slot에 올려 「빠른 level 상태」로 간주하고 schema마다 차례로 적용한다. 같은 절차·같은 예산이므로 `mel-nosleep` 대 `mel-full`, `hope` 대 `hope-nosleep`이 같은 효과를 재는 짝이 된다.
- 교차(S-b): schema 여럿과 일반 텍스트 KL 항을 한 배치에 섞는다. 한 schema만 연속으로 넣지 않는다.
- 증류 목표(S-c)를 기본으로 하고 pseudo-sample 생성(S-a)을 보조로 둔다. 병합(S-d)은 한 schema 단위·낮은 계수에서만 쓴다.

## 8. C7. schema 형성과 뇌과학 (「언제 새 schema를 만들고 언제 기존 것을 고치는가」)

### 8.1 읽은 수준 (정직하게)

- 본문 일부로 읽은 것: Kumaran–Hassabis–McClelland 2016(CLS 갱신, N40, Stanford 공개 PDF), van Kesteren 외 2012(SLIMM, N41, 공개 PDF), Gershman 외 2017(eLife, 카탈로그 N07, 저자 공개 PDF), ART 서베이(S226).
- 검색 요약만(2차): Sinclair & Barense 2019(TiNS 42(10), N42). 본문은 열지 못했다(PubMed·저자 사이트 접근 실패).
- 열지 못한 것(미확인): Tse 외 2007·2011, McClelland 2013, Rumelhart–Norman, Piaget, ACh 모드 이론.

### 8.2 선택한 이론과 설계 규칙

| 이론(수준) | 핵심 내용(위치) | 「새로 만들기 대 고치기」 설계 규칙 | 유추 수준 |
|---|---|---|---|
| CLS 갱신(본문 일부 p.1\~2·4·6\~7·12\~14·16, Box 8) | 신피질은 천천히·구조화된 지식을, 해마는 빠르게·개별 사례를 학습한다. replay로 교차 학습해 파국적 간섭을 피한다. 새 정보가 기존 구조와 일치하면 신피질도 빠르게 통합한다(McClelland 2013 시뮬레이션: 일치 정보는 기존 지식을 해치지 않고 빠르게 학습되고 불일치 정보는 훨씬 느리고 교차 학습이 필요하다). 신피질 학습 속도는 「느리다」가 아니라 「사전 지식에 의존한다」(p.13, p.16) | R1: 빠른 store와 느린 가중치를 나누고 느린 쪽으로는 교차 replay로만 옮긴다(Sleep). R2: 정합도가 높은 정보는 그 schema에 바로 쓰고, 정합도가 낮은 정보는 느린 쪽에 직접 쓰지 않고 store의 별도 항목으로 둔다 | 구조 대응(해마↔store, 신피질↔slow level). R2의 근거는 소형 신경망 시뮬레이션이며 LM 증거가 아니다 |
| SLIMM(본문 일부 p.211~218) | 일치(congruent) 정보는 mPFC가 공명을 감지해 신피질 연결을 직접 강화하고 MTL을 억제한다(별도 instance를 만들지 않음). 불일치(incongruent, 우세 schema와 어긋남=예측 오차 큼)는 공명이 없어 MTL이 새 instance로 묶는다. 약하게 일치하면 양쪽이 다 약해 부호화가 가장 나쁘다(Fig 2b). 우세 schema와 무관한 부수 요소는 억제된다(Fig 3d). 이미 예측되는 것은 부호화할 이유가 없다(Box 2). 새로움은 「어떤 schema와도 안 맞는 것(unrelated)」과 「우세 schema와 어긋나는 것(incongruent)」으로 나뉘며 후자만 기억을 높인다(용어 설명) | R3: 정합 높음+오차 낮음 → 쓰지 않는다(동화). R4: 정합 높음+새 요소 → 그 schema에 쓰되 schema와 무관한 부수 token은 쓰기에서 뺀다(조절). R5: 정합이 중간(애매)이면 쓰지 않고 되묻기로 보낸다(SLIMM의 「중간 정합에서 부호화 최악」 예측에서 온 제안). R6: 정합이 낮은데 불일치가 크면 새 항목으로 분리 저장한다(형성) | 구조 대응. R5는 예측을 설계로 옮긴 것이라 근거가 약하다. 저자들도 「단순한 틀이고 일부는 아직 시험되지 않았다」고 쓴다(p.217) |
| 잠재 원인 추론 = Gershman 2017(본문 일부 p.1·5·7·10·12\~14·16·19\~21) | 연상 학습(원인마다 delta rule)과 구조 학습(Bayes 규칙으로 잠재 원인 사후분포)이 EM처럼 교대한다. 사전은 단순성(CRP: 원인 수가 적은 쪽을 선호하되 무한 허용)과 인접성(가까운 시간은 같은 원인)이다. 「어떤 기존 원인도 현재 입력을 충분히 예측하지 못하면 새 기억이 만들어진다」(p.1). 예측 오차는 연상 학습(기존 수정)이나 구조 학습(새 원인)으로 줄어든다. Fig 3: 오차가 작으면 기존 원인의 사후가 높지만 가중치 변화가 작고, 오차가 매우 크면 새 원인이 되어 기존 기억 변화가 작아지며, 중간의 「sweet spot」에서 기존 기억 변화가 최대다. 재노출이 많을수록·기억이 오래될수록·기억이 강할수록 수정이 약해진다(Fig 6). α(concentration)가 새 원인 경향을 정한다(Fig 5). 반복 EM(「rumination」)으로 경계 사례가 옛 원인에 흡수된다(Fig 11~12) | R7: 판정은 {기존 schema k들, 새 schema}의 사후 비교다. 새 후보의 사전은 α에 비례한다(CN-DPM 식 8과 같은 꼴). LM에서는 likelihood를 NLL로 대체한다(근거 없는 제안). R8: 쓰기 크기는 사후확률에 비례한다(Select-TTT λ_i와 같은 모양). R9: 조절을 허용하는 오차에 상한을 둔다. 상한을 넘으면 형성이다(확장 E1). R10: 오래되고 강한 schema일수록 수정을 보수적으로 한다(쓰기 배수↓, probe 엄격)(근거 없는 이식). R11: 경계 사례를 쓰기 step 반복으로 옛 schema에 흡수시키는 것이 되는지 S5에서 볼 수 있다(근거 없는 제안) | 계산 모델이라 이식이 가장 쉽다. 그러나 근거 데이터는 쥐·사람의 conditioning 행동이고 LM 이식의 직접 증거는 없다. 저자 스스로 「추상적 계산 수준의 이론」이라고 한다(p.1) |
| ART(본문 일부, 서베이 §2 Alg 1·식 7·19) | 후보를 활성 순서로 검사해 match M_J가 vigilance ρ 이상이면 공명하고 학습한다. 아니면 reset하고 다음 후보를 본다. 모두 실패하면 새 category를 만든다. 「uncommitted node」는 항상 통과한다. 낮은 ρ는 일반화를 낳는다. 군집 수 선택이 ρ 선택으로 바뀐 것이다 | R12: 후보를 정합도 순으로 검사해 첫 통과 schema에 쓰고 전부 실패하면 새로 만든다. 「빈(영 변화량) schema」를 항상 마지막 후보로 둔다. ρ 하나가 granularity 노브다 | 신경과학 이론이자 공학 알고리즘이다. 알고리즘으로서는 직접 근거이고 LM 근거는 아니다 |
| 예측 오차 기반 재고정(2차: 검색 요약, Sinclair & Barense 2019) | 약한 재활성은 불안정화하지 않고, 중간 수준은 갱신하고, 더 큰 예측 오차에서는 새 기억이 생긴다는 비단조 가소성 가설 | 잠재 원인 추론의 R9와 같은 방향의 보강으로만 쓴다 | 본문 미확인. 보강 용도로만 |
| 사건 분할(EM-LLM 본문 일부 §3.2) | surprise가 이동 창의 μ+γσ를 넘는 token을 경계로 본다(γ=1이 대부분 최선). 사람이 지각한 사건 경계와 가깝다(Fig 4, 2차 data) | R13: 스트림 안의 surprise 급상승은 context 경계 후보다. P1은 조각 단위 입력이라 필요 없고 P2 이후 | 신경과학 직접 열람 없음 |

- 비유에 그치는 것(근거 약함): Piaget의 동화·조절(사용자 용어, 직접 확인 안 함), Rumelhart–Norman의 accretion·tuning·restructuring(미확인), ACh 인코딩/인출 모드(미확인).

### 8.3 규칙과 arm·시험의 대응 (제안)

| 규칙 | v0에서의 구현 | 시험 |
|---|---|---|
| R1·R2 | 정합이 높으면 해당 schema에 직접 쓰고, 낮으면 store 별도 항목 | mel-full 대 mel-alwayswrite, S3 |
| R3 | 동화에서 쓰기 0 | mel-alwayswrite 대 mel-full(쓰기 수·품질) |
| R4 | 부수 token 쓰기 제외(마스크) | S1b에서 마스크 유무 비교(근거 없는 제안) |
| R5 | 판정 중간대는 되묻기로 | S5, ask 지표 |
| R6·R9 | 확장 E1(τ_cap) | S5, 판정 혼동 행렬 |
| R7 | 후보 NLL 검증 | S2 |
| R8·R10 | 쓰기 배수 λ | S1(배수 유무) |
| R12 | 후보 순서 검사+빈 schema | S2 |

- 8.4 요약: 세 이론(CLS, SLIMM, 잠재 원인)이 같은 방향으로 말한다. 「정합이 높으면 그 schema에 쓰고, 정합이 낮으면 따로 둔다. 오차가 너무 크면 고치지 말고 새로 둔다.」 이것을 판정 규칙의 설계 가정으로 삼되, LM에서 성립한다는 직접 근거는 없다(찾지 못함).

## 9. C8. 종합: P1 v0 설계안 (전부 제안. 근거는 해당 절을 가리킨다)

### 9.0 한 장 그림

```
입력 조각 x ─(1) adapter 끈 forward: 평균 은닉 key, 활성 지지 집합 U, token NLL ℓ0 ─(2) cosine 후보 k_c개
  ─(3) 후보를 slot에 올려 forward(NLL 검증: 설명 이득 G, 잔여 놀람 z) ─(5) 판정 ─┬ 동화: 쓰기 0, r=1
                                                                                     ├ 조절: 올린 schema만 n_a step 쓰기+probe 게이트, r=1
                                                                                     └ 형성: 가장 가까운 schema 임시로 올려 r=2 추정+세 요소 응답, 버퍼 보관 → 새 schema
store: 상주(활성 slot 포함)·내린 것(host 메모리)·보관(디스크). 항목 = (key, 지지 집합, label, 층별 LoRA A·B, 통계, 계보, 해시).
질문 q: 후보를 올려 짧은 답의 신뢰(평균 log-prob)로 schema 선택. 모두 낮으면 형성(되묻기). 쓰기 없음.
```

### 9.1 C8-1. 빠른 가중치를 어디에 두는가, 단위의 크기, schema 하나의 byte

(1) 운반체(carrier) = 전 층 FFN down-proj(W_down: ffn→d)에 붙인 rank-r LoRA(A: r×ffn, B: d×r). B=0 초기화라 함수가 보존된다.

- 근거: FFN을 key–value memory로 보는 관점(Locas §2.1 식 1~3, ROME §3, KN §2). down-proj를 빠른 가중치로 쓰는 선례(IP-TTT §3.1, D2L의 MLP down-proj rank 8, MEMIT의 W_out). 앞쪽 층·FFN에 두면 memorization이 강하고 포화가 늦다(BLK App E, 8B). W_down의 입력이 FFN 활성 z이므로 LoRA의 A·z는 활성의 r차원 사영이다. 「활성에서 만든 기록」이라는 읽기(R-b)와 맞는다.
- 층·행렬의 정확한 선택은 근거 없는 제안이다. S1이 {down 전층, down 매5층, 7행렬}을 같은 byte로 비교한다.

(2) 선택지와 byte (내 계산. 식은 아래, bf16 = 2 byte/param)

| 선택지 | 135M params | 135M bf16 | 360M params | 360M bf16 | 비고 |
|---|---|---|---|---|---|
| down 전층 r=4 | 253,440 | 0.51MB | 450,560 | 0.90MB | |
| down 전층 r=8 (v0 기본) | 506,880 | 1.01MB | 901,120 | 1.80MB | 제안 |
| down 전층 r=16 | 1,013,760 | 2.03MB | 1,802,240 | 3.60MB | |
| down 전층 r=32 | 2,027,520 | 4.06MB | 3,604,480 | 7.21MB | |
| down 매5번째 층(6개) r=8 | 101,376 | 0.20MB | 168,960 | 0.34MB | 저비용 변형 |
| down 매5번째 층(6개) r=16 | 202,752 | 0.41MB | 337,920 | 0.68MB | 같은 byte 비교용 |
| 7행렬(q,k,v,o,gate,up,down) 전층 r=8 | 2,442,240 | 4.88MB | 4,341,760 | 8.68MB | 다른 조사(base-env-compute.md)의 LoRA r=16(4.88M·8.68M)의 절반 |
| Locas-GLU r=16 | 829,440 | 1.66MB | 1,474,560 | 2.95MB | 3·L·d·r |
| Locas-GLU r=64 | 3,317,760 | 6.64MB | 5,898,240 | 11.80MB | |
| 활성 희소 열(k=64/층, d차원 값) | 1,105,920 | 2.21MB | 1,966,080 | 3.93MB | index 별도 3.8~4.1KB |
| KV prefix p=64 token | 737,280 | 1.47MB | 1,310,720 | 2.62MB | 2·L·KV·head_dim·p |
| (비교) W_down 전체 변화량 | 26,542,080 | 53.1MB | 78,643,200 | 157.3MB | 전층 |

- 식: down-proj LoRA 전층 = L·r·(ffn+d). 135M: 30·r·(1536+576) = 63,360·r. 360M: 32·r·(2560+960) = 112,640·r. 7행렬은 층마다 r·Σ(in+out): 135M 10,176·r·30, 360M 16,960·r·32.
- 항목의 나머지(어림): key 135M 1.15KB·360M 1.92KB(bf16), 지지 집합 index 30층×64×2B = 3.8KB, label ≤256B, 통계·시계·계보·해시 <1KB. 합쳐 약 5~6KB로 LoRA의 0.6% 이하다.

(3) 단조 증가와 내리기 (어림)

- 용량: schema 1.0MB(135M, r=8)이므로 100개 100MB, 1,000개 약 1.0GB, 10,000개 약 10GB다. 12GB GPU에서 기반·activation 여유 1.5GB(근거 없는 가정)를 빼면 이론상 약 1만 개가 상주할 수 있다. 따라서 P1의 내리기는 용량 때문이 아니라 기제 시연이다. P4 규모에서 의미가 커진다.
- host: RAM 27GB 중 가용 약 20GB(base-env-compute.md E4-1, 다른 작업과 공유). 1GB를 내린 것 층에 두면 약 1,000개. 디스크는 보조 HDD 여유 3.3TB(base-env-compute.md E4-1).
- 올리기·내리기 지연(어림, 대역폭은 근거 없는 가정): 1MB를 host 메모리 복사 10\~20GB/s → 0.05\~0.1ms, PCIe 10\~15GB/s 가정 → 0.07\~0.1ms, NVMe 1\~3GB/s → 0.3\~1ms, HDD 100\~200MB/s → 5\~10ms+탐색. 실제로는 파일 열기·Python 오버헤드가 지배할 가능성이 크다(판단). 전부 P1-T04 실측 대상이다.
- 올리기는 텐서를 활성 slot에 복사하고 W에 합치지 않는다. 합치면 보장 (8)(올린 뒤 같음)이 bf16 반올림 때문에 깨진다. 추가 forward 비용: 층당 r(ffn+d)/(층 params) = 8·2112/3.54M ≈ 0.5%(어림, 135M).

(4) 한 번에 schema 하나만 올린다. 근거: 합산 붕괴(D2L-A Table 10), 병합 손실(LM Table 3). 합성은 열린 항목이다.

### 9.2 C8-2. 정보 조각 하나가 들어왔을 때의 처리 순서와 단계별 계산량

F = 조각 N_p token의 forward 비용(§3.4). 135M·N_p=256에서 F ≈ 57 GFLOP, 360M에서 166 GFLOP(어림).

| 단계 | 하는 일 | 계산량 | 근거 |
|---|---|---|---|
| (1) 서명 | adapter를 끈 forward. 평균 은닉(중심화·정규화), 활성 지지 집합 U, token NLL ℓ0를 한 번에 얻는다 | 1F | CaLLM §3.2, MEMOIR Eq 3 |
| (2) 찾기 | store key와 cosine, 상위 k_c(=3). f=최대 cosine, margin | O(M·d) ≈ 무시 | CaLLM |
| (3) 올리기+검증 | 후보를 slot에 복사(지연 §9.1)하고 forward해 ℓj, G_j, E_j, z_j를 얻는다 | k_c·F (+ 올리기 지연) | Select-TTT Table 4, CN-DPM 식 8 |
| (4) 오차 | G_j = mean(ℓ0−ℓj), E_j = q90(ℓj), z_j = (E_j−μ_j)/σ_j | 0 (3과 공유) | EM-LLM 식 1(μ+γσ) |
| (5) 판정 | §4.8의 규칙 | 0 | §4.8 |
| (6a) 동화 | 쓰기 없음. 응답·계속 처리만 | 0 | |
| (6b) 조절 | 올린 schema만 n_a(=3) step 쓰기(CE+증강), norm clip, 쓰기 뒤 probe 게이트(실패 시 rollback) | n_a·2F + probe ≈ 6.75F | Locas §2.4, TempLoRA Fig 2, Janus(유추) |
| (6c) 형성 | 가장 가까운 schema를 임시로 올려 r=2로 추정, 세 요소 응답 생성, 조각을 버퍼에 보관. 사용자 답 또는 m개 조각이 모이면 새 schema 생성(n_f=10 step) | 응답 ≈ 0.4F, 생성 시 n_f·2F = 20F | CN-DPM Alg 1(STM→sleep), D-57 |
| (7) 커밋 | slot → store 복사, key EMA 갱신(p←(p+e)/2, CaLLM), μ·σ 갱신, 해시·계보 기록. 상주 용량 초과 시 가장 덜 쓴 것을 내림(LRU) | 복사 비용 | CaLLM(repurpose) |

- 경우별 합계(§6.3): 동화 ≈ 2F, 조절 ≈ 10F, 형성 ≈ 24F.
- 판정 임계(τ_f, τ_G, τ_z)와 q90·λ의 정의는 근거 없는 제안이다. dev에서만 정하고 봉인한다.
- 질문 q: (1)(2)와 후보 k_c개의 짧은 디코딩(≤16 token)만 한다. 후보당 ≈ F + 16·(F/N_p).

### 9.3 C8-3. 바깥 loop에서 학습하는 것과 하지 않는 것

| 항목 | 학습 여부 | 방법 | 목적(손실) | 학습 규모(어림) |
|---|---|---|---|---|
| 기반 가중치 | 안 한다(동결) | — | 함수 보존 | — |
| schema 내용(LoRA) | 바깥 loop가 아니라 online 쓰기로만 | 안쪽 gradient step | 쓰기 손실 §3.5 | — |
| key·후보 선택·판정 | 안 한다(규칙) | dev 격자 보정 | macro-F1 또는 Composite Risk | 임계 3\~4개×20 격자 = 8,000\~160,000 조합의 dev 평가 |
| (O1) 쓰기의 초기값·step 크기·층별 lr | 선택(v0.5) | meta-학습: 안쪽 1~3 step을 펼쳐 first-order 또는 2차 미분 | L_outer = CE(답 ∣ 다른 표면 질문; 쓴 뒤 slot) + β·KL(base‖slot; 무관 텍스트) + 함수 보존 항 | 에피소드 5×10^4 ≈ 1.1시간(135M)·2.2시간(360M), 5×10^5는 11·22시간 |
| (O3) loop 감쇠 계수·창 진입 adapter | 선택: 짧은 적응 학습 | r∈{1,2} 표집, LM CE+KL(r=1 출력‖기반) | LM CE+함수 보존 | 10^7 token 0.17\~0.49시간, 10^8 token 1.65\~4.87시간, 10^9 token 16.5\~48.7시간 |
| Sleep 단계 | 다른 조사(hope-sleep-sources.md)와 P1-T17이 정한다 | | | |

- 학습 규모의 식(어림): 시간 = token 수 / 처리량. 처리량은 base-env-compute.md E3-3의 재귀 모듈 경로 기준 token/s로 135M 16.8K(1차 근사)·11.2K(2차), 360M 8.5K·5.7K다(다른 조사(base-env-compute.md)의 「근거 없는 어림」을 그대로 빌림). O1의 에피소드당 token 환산 T_ep = k·N_p + N_q = 3×256 + 128 = 896 token(어림). 5×10^4 에피소드 = 4.48×10^7 token을 2차 처리량으로 나눈다: 135M 4,000초, 360M 7,860초.
- 다른 조사(base-env-compute.md)는 학습 token 규모 자체를 5천만~5억(10배 불확실)로 본다. 이 표는 그 범위의 아래쪽·중간을 읽은 것이다.
- `mel-untrained` = O1·O3를 건너뛴 arm이다. 「학습된 구조 parameter의 기여」를 잰다.
- 필요한 data의 모양: (a) 일반 텍스트 조각(loop 적응과 KL 항). (b) 세계 생성기 episode: {world_id, context_id, 조각 목록(시간순), 증강 조각, 질문 목록 {표면 id, 종류(회수·결합·정정·새 사례), 답}, 이웃 context(근접 오차용), 정정 조각 표지}. 훈련 world는 dev·test world와 nonce 이름·template·구조 파라미터를 분리한다(roadmap P1 「실제 일」). 세계 생성기는 다른 조사(data-spec.md)의 담당이므로 필요 항목을 요청한다(§12 D-RC-6).
- 상한: 바깥 loop가 단일 구조 family에 맞춰지므로 「일반 능력」이라 쓰지 않는다(등급 2).

### 9.4 C8-4. HOPE(Sleep) 군과의 차이는 정확히 어디서 나는가

- 가능하다: 같은 기반, 같은 빠른 level 운반체, 같은 쓰기 규칙, 같은 Sleep 위에서 「context별로 떼어 저장하고 골라 올린다」만 다른 형태를 만들 수 있다. 세 단계 대조가 된다.

| 구성요소 | hope | mel-nostore | mel-full | 차이의 출처 |
|---|---|---|---|---|
| 기반·운반체(빠른 level) | 같음 | 같음 | 같음 | 없음(제안: 운반체 = hope의 빠른 level의 low-rank 변화량. 정확한 대응은 P1-T17이 정함) |
| 쓰기 규칙(step·lr·증강·clip) | 같음 | 같음 | 같음 | 없음 |
| Sleep 절차 | 있음 | 있음 | 있음(schema별 적용) | 적용 단위만 다름 |
| 쓰기 gate | hope의 surprise gate | 판정이 gate | 판정이 gate | hope → nostore: 판정 |
| loop·depth | r=1 | 경우별 | 경우별 | hope → nostore: 경우별 계산 |
| 되묻기·형성 | 없음 | 있음(형성 = 되묻기 응답+그 하나의 state에 계속 쓰기) | 있음(되묻기 뒤 새 schema 생성) | nostore에서 형성은 새 schema를 만들 곳이 없다(제안) |
| context 경계에서 운반체 상태 | 계속 누적 | 계속 누적 | 떼어 저장하고 교체 | nostore → full: 분할·저장·올리기 |

- 예산 일치 규칙(제안): `mel-nostore`의 운반체 용량 = `mel-full`의 상주 slot 하나(rank 8). `mel-full`의 총 store bytes 증가는 비용으로 장부에 보고한다(roadmap 용량 열).
- 따라서 「hope → mel-nostore」는 판정과 경우별 계산의 기여, 「mel-nostore → mel-full」은 떼어 저장·올리기의 기여다. mel-nosleep·mel-untrained·mel-alwayswrite·mel-fixdepth는 각각 Sleep·학습된 구조·쓰기 gate·계산 배분의 단일 절제다.

### 9.5 C8-5. 대안과 전환 조건

| 대안 | 정의 | 장점 | 단점 | <1B 근거 |
|---|---|---|---|---|
| A (v0) gradient 기반 test-time LoRA | 조각을 LM CE로 몇 step 쓴다(+규칙 증강) | 바깥 학습 없이 작동, 함수 보존, 0.5~7B에서 선례(Locas, CDM, TempLoRA, SEAL) | step당 2F, 증강 문제, 하이퍼 민감(TempLoRA Fig 2) | Locas Table 1(0.6B), CDM(0.5B), TNN(117M) |
| B forward 한 번: (B1) 닫힌형 outer-product(IP-TTT·MEMIT식) 또는 (B2) hypernetwork(D2L·GA식) | 갱신량을 forward로 만든다 | 비용 ≈ F, 스트리밍 쓰기 | (B1) 쓰기 목표 투영을 바깥 loop로 학습해야 함(IP-TTT: Conv1D·W_target) 또는 v\*를 최적화해야 함(MEMIT 25 step). (B2) 메타학습이 큼(D2L 28B token, GA 8×H100 20시간)이고 정보 손실(GA 40.2 대 66.0) | 찾지 못함(≥2B·4B) |
| C 활성 희소 갱신(H2·H3) | 활성 상위 뉴런 열만 쓴다 | 간섭이 구조적으로 작다(SMF NQ F1 하락 11% 대 LoRA 71%·full FT 89%) | memory-layer 개조 또는 residual memory 필요, 선택 이득은 작음(Locas Table 2) | ISMF(0.5B 3층 교체+healing, 정량표 없음) |
| D KV prefix(cartridge) | context별 학습 prefix | MMLU 보존(54.7→54.3), 이어 붙여 조합(Fig 7) | context 길이 소비, 3B 이상 보고 | 없음 |

전환 조건 (제안. 아래 임계는 근거 없는 제안이며 P1-T03에서 결과를 보기 전에 봉인한다)

| 결과 | 전환 |
|---|---|
| S1: 다른 표면 질문의 이득 비율 ρ < 0.25(135M·360M 둘 다, 최선 증강, step ≤10) | 기반을 1.7B로 올리거나(D-55) 대안 C·D를 시험 |
| S1: 3 step 쓰기 시간이 조각 forward의 5배를 넘고(host CPU), 닫힌형 쓰기(B1)가 A 이득의 80% 이상 | B1로 전환 |
| S1: 증강 없이도 ρ가 증강한 것과 같다 | 증강을 제거(세계가 쉽다는 뜻이므로 어려운 세계로 재시험) |
| S2: 판정 macro-F1 < 0.7(이웃 context 포함) | 판정에서 cosine 임계를 빼고 NLL 검증만 쓰거나 K4(cue span)로 바꾼다. 그래도 < 0.7이면 판정 한계를 명시하고 mel-oracle 중심으로 보고 |
| S3: 누적 단일 adapter ≥ 분리 adapter의 90% | store 이득을 주장하지 않는다. 쓰기 압력(context 수↑, rank↓)을 올려 재시험 |
| S3: schema 간 delta 코사인 > 0.3 또는 합성 붕괴 | 대안 C(희소 열) 시험 |
| S4: 모든 창에서 r=2의 PPL이 +1% 초과 악화 | loop를 형성 경로에서 제거(계산 순서는 step·검증으로만) |
| S5: 상한 E1이 혼동 행렬을 개선하지 못함 | E1 삭제 |

## 10. C8 계속. 직접 시험과 가장 위험한 가정·spike

### 10.1 C8-6. 기제마다 「설계대로 동작한다」를 보이는 가장 직접적인 시험 (인과 개입 포함)

공통 원칙(제안): 모든 시험은 evaluator 전용 oracle을 learner에 노출하지 않고(보장 7), 같은 CLI·같은 장부에서 돌며, 사전 명세한 기준을 결과 전에 봉인한다. 아래 기대값은 설계가 맞을 때의 방향이고 수치 기준은 P1-T03에서 정한다.

| ID | 기제 | 개입(무엇을 바꾸는가) | 지표 | 설계대로면 | 실패했을 때의 해석 | 관련 arm·보장 |
|---|---|---|---|---|---|---|
| V-S1 | store | wrong-schema swap: context i의 질문에 {맞는 schema i, 틀린 schema j(이웃·먼 것), 비움, norm을 맞춘 랜덤 LoRA}를 올린다 | specificity 행렬 M_ij, 대각 우세비 mean M_ii / mean M_ij(i≠j) | M_ii > 비움 ≥ M_ij, 랜덤 LoRA ≈ 비움 | M_ii ≈ M_ij면 내용이 context 특이적이지 않다(형식·일반 효과를 학습). 랜덤 LoRA가 이득이면 이득은 내용이 아니라 형식·분포 이동이다. M_ii ≈ 비움이면 쓰기가 질문에 못 쓰인다(S1 문제) | mel-full, mel-oracle |
| V-S2 | store | store 제거: 쓴 뒤 항목을 제거(= 기반). Sleep 뒤에도 제거 | 정확도가 기반 수준으로 돌아가는가. Sleep 뒤 유지율 R_c(§7.3) | 제거 전 > 제거 후 ≈ base. Sleep 뒤 R_c > 0 | 제거해도 유지되면 지식이 기반의 사전 지식·질문의 단서·누출에서 왔다. Sleep 뒤 R_c ≈ 0이면 Sleep이 공고화를 못 했다 | mel-nosleep, 보장 5 |
| V-S3 | store | 비간섭: schema A를 조절한 뒤 B의 텐서 해시와 B의 정확도 | 해시 동일, 정확도 불변 | 둘 다 동일 | 해시가 다르면 slot·텐서 공유 버그(계약 FAIL). 정확도만 변하면 전역 상태(key 통계 등)가 샌다 | 보장 9 |
| V-S4 | store | 왕복: 내리기→올리기(상주→host→디스크→올림) | bit-exact 일치, 출력 동일, 층별 지연 | 같음 | 다르면 직렬화·dtype 버그. 지연이 크면 파일 열기·Python 오버헤드(측정만 보고) | 보장 8 |
| V-S5 | store | mel-full 대 mel-nostore, 조건 A→B→A와 context 8개 교대 | A 재방문 정확도, 최초 과제 재평가, 원능력 | nostore가 A 재방문에서 하락(CDM Table 1의 누적 붕괴 유추), full은 유지 | 차이가 없으면 쓰기 압력이 약하거나(용량 충분, context가 겹침) 판정이 틀려 full도 섞였다. 압력(context 수↑·rank↓)을 올리기 전에는 「store 이득 없음」이라 쓰지 않는다 | mel-nostore |
| V-S6 | store | context 수 N=2·4·8·16·32 | 정확도 대 N | 완만한 저하 | 급락 지점이 용량 한계(rank·key 구분) | |
| V-C1 | switch | 판정 혼동 행렬: 생성기 label 대 규칙 판정. 이웃 층(같은 구조·다른 조건, 같은 조건·다른 개체)을 따로 | macro-F1, 신호별 AUROC(f·G·z) | macro-F1 높고 이웃 층에서 유지 | 이웃 층에서만 무너지면 UPP형 실패(embedding 한계). 신호별 AUROC로 어느 신호가 약한지 본다 | mel-oracle |
| V-C2 | switch | 판정 무작위화: 같은 경우 비율을 무작위로 배정(가칭 mel-randjudge). 또는 동화↔조절 label을 뒤바꿈 | 품질·쓰기 수·FLOPs | 규칙 판정 > 무작위 | 같으면 판정이 기여하지 않는다. 과제가 판정을 필요로 하지 않거나(쉬움) schema 올리기만으로 충분하다 | mel-noswitch |
| V-C3 | switch | 쓰기 gate 끄기(mel-alwayswrite), 판정 끄기(mel-noswitch) | 품질, 원능력, 쓰기 수 | 둘 다 품질 또는 원능력이 나쁨(무관 쓰기는 해롭다: Select-TTT Fig 1) | 차이가 없으면 쓰기 예산이 작아 해가 안 보인다 | mel-alwayswrite, mel-noswitch |
| V-C4 | switch | evaluator가 맞는 schema를 알려 줌 | 판정 손실 = oracle − 규칙 | 작음 | 크면 판정이 병목이다. 작은데 품질이 낮으면 쓰기·저장이 병목이다 | mel-oracle(승패에서 제외) |
| V-C5 | switch | 형성 입력: 되묻기 응답과 사용자 답 뒤 새 schema | ask recall·precision·needless-ask·Composite Risk(§5.4), 세 요소 형식 검사, 답 뒤 그 context 질의 정확도 | 형식 100%(구성상), recall 높고 needless 낮음, 새 schema 뒤 정확도 상승 | 형식이 깨지면 버그. recall이 낮으면 판정이 형성을 놓친다(GRAB의 QC형: 틀린 근거에 속음). needless가 높으면 임계가 빡빡하다 | mel-noask |
| V-C6 | switch | τ_f 스윕 | 오라우팅률 대 품질 곡선 | 오라우팅이 늘면 품질이 내려감(BLK Q9) | 곡선이 평평하면 틀린 schema의 피해가 작아 판정이 덜 중요하다 | |
| V-C7 | switch | 나중 정보가 앞 정보를 고친 경우 | step 수별 교체율, 이전 값 억제, 다른 사실 보존 | step이 늘면 교체율↑, 다른 사실 유지 | 교체가 안 되면 쓰기 step·lr 부족(TTT-EC Eq 12: ∝1/η). 다른 사실이 깨지면 쓰기 과다 | |
| V-D1 | system 1/2 | 계산량 순서: 경우별 FLOPs와 wall time | 평균·분위수, 부트스트랩 순서 검정 | 동화 < 조절 < 형성 | 구성상 성립해야 하므로 실패하면 구현 버그(경우가 다른 경로를 안 탄다) | 상한 문구 「순서만」 |
| V-D2 | system 1/2 | 고정 깊이(mel-fixdepth): 모든 입력이 조절 경로의 계산 | 같은 입력 비용 대 품질 | fixdepth 비용 ≥ 판정 기반, 동화 입력 품질 차이 ≥ −δ | fixdepth의 품질이 높으면 판정 기반 배정이 품질을 깎는다(상한 문구 위반 위험) | mel-fixdepth |
| V-D3 | system 1/2 | 같은 평균 FLOPs로 무작위 배정 | 품질 | 판정 기반 ≥ 무작위 | 같으면 「맞게 배정해서」가 아니라 「더 써서」다. 품질 주장을 하지 않는다 | |
| V-D4 | system 1/2 | loop 무해성과 함수 보존: r=2 대 r=1, slot 비움·r=1이 기반과 같은가 | PPL, 소규모 QA, 출력 차 허용오차 | PPL +1% 이내, 출력 동일 | 악화하면 loop를 형성 경로에서 뺀다(순서는 step·검증으로 유지). 함수 보존이 깨지면 계약 FAIL | 보장(함수 보존) |
| V-R1 | 학습 | mel-untrained(O1·O3 생략) 대 mel-full | 품질, 쓰기 일반화 | full ≥ untrained | 같으면 바깥 loop 학습이 기여하지 않는다(P1은 학습 구조 이득을 주장하지 않는다) | mel-untrained |
| V-R2 | 학습 | 쓰기 일반화 3층: 같은 표면 / 다른 표면(paraphrase) / 구조 추론, 증강 유무 | 층별 정확도, ρ(§10.2 S1) | 같은 표면 ≥ 다른 표면 ≥ 구조 추론, 증강이 둘째·셋째를 올림 | 첫째만 오르면 암기만 한 것(SEAL +0.8p 유형) | |
| V-R3 | 학습 | Sleep: mel-nosleep, hope-nosleep, replay-only | Sleep 전후 품질, R_c, 이중 적용 검사(§7.3), 원능력(§7.4) | Sleep 뒤 R_c>0, 원능력 유지 | 이중 적용이면 항목 재적합 필요. 원능력이 깎이면 KL 항·교차 replay 부족 | mel-nosleep |

### 10.2 C8-7. 가장 위험한 가정 다섯 개와 가장 싼 확인 (spike. 이번 조사에서는 하나도 실행하지 않았다)

| ID | 가정 | 왜 위험한가(근거) | 반증되면 |
|---|---|---|---|
| R1 | 135M·360M에서 몇 step 쓰기가 다른 표면의 질문에 쓰인다 | 원문 쓰기는 일반화가 약하다(SEAL +0.8p, P31 9.7%). 소형 자기 증강은 약하다(BLK Q6). 1B 미만 test-time 쓰기 보고는 TNN(117M, perplexity)·Locas(0.6B, PPL)뿐이다 | 기반 상향(1.7B) 또는 대안 C·D, 증강 출처 재결정 |
| R2 | 규칙 신호가 이웃 context를 가른다 | 같은 영역·다른 내용에서 embedding 거리는 약하다(UPP AUROC 0.550). 소형에서 NLL 신호의 분리도는 찾지 못했다 | cue span key·NLL 검증만 사용, 또는 학습된 key(O1 확장) |
| R3 | 분리 저장이 이 규모에서 누적 단일 adapter보다 낫고 schema끼리 안 섞인다 | CDM Table 1은 0.5B에서 근거가 있으나 상대 규모·쓰기 압력이 다르다. LoRA 질량이 세계 크기에 비해 크면 둘이 같아질 수 있다 | store 이득 주장 불가, 압력 재설계 |
| R4 | 학습 없는 감쇠 loop(r=2)가 해롭지 않다 | 감쇠 없으면 붕괴(TFL App G.1), 창이 크면 악화(Table 2), 0.6B 이득 +0.5pp뿐, 135M에서 MoR은 vanilla보다 나쁨 | loop 제거. 계산 순서는 step·검증으로 |
| R5 | 「더할 정보」 신호(G·z)와 비단조 상한이 의미 있고 형성 응답 틀이 유효하다 | 문헌 신호는 ≥3B(Select-TTT·EM-LLM)이고 놀람이 너무 크면 새로 둔다는 규칙은 신경과학 유추뿐이다(Gershman Fig 3) | E1 삭제, 판정을 정합 신호만으로 단순화 |

| ID | 절차(하루 이내) | 장치 | 지표와 성공 기준(제안, 근거 없음) |
|---|---|---|---|
| S1 쓰기 일반화(≈6시간) | SmolLM2-135M·360M(base) 위에 전층 down-proj LoRA r∈{4,8,16}과 위치 변형(down 전층 r=8, down 매5층 r=16, 7행렬 r=8)을 붙인다. 장난감 세계(nonce 개체 200개×사실 4종, 조건 A·B 규칙)의 조각 N_p=128~256 token을 k∈{1,3,10} step 쓴다. 증강 {없음, 문장 순서 섞기×4, 학습용 template 변형×4}. 질문 {같은 표면, 다른 표면, 2-hop 결합, 정정}. 비교: base, ctx-full(조각을 prompt에), 쓰기. S1b: 지지 집합 한정(H2) 대 H1을 같은 byte로 | 노트북 12GB GPU(권장). host CPU는 step당 0.29~0.83초(§3.4)라 가능하나 느리다 | ρ = (acc_쓰기 − acc_base)/(acc_ctxfull − acc_base)를 다른 표면에서. 성공: ρ ≥ 0.5, 일반 텍스트 PPL 변화 ≤ +1%. 반증: ρ < 0.25 |
| S2 판정 분리도(≈3시간) | 세계 20개×조각 10개(이웃 쌍 포함)에서 서명 {K1, K2, K3(지지 집합 Jaccard), K4(cue span 위치)}를 비교한다. NLL 검증은 S1이 만든 schema 8개로 한다 | host CPU로 충분(forward만, 135M 조각당 0.29초) | 같은 context 대 다른 context AUROC, 이웃 쌍 AUROC, 판정 macro-F1. 성공: 이웃 AUROC ≥ 0.8(NLL 검증 포함). 반증: ≈ 0.55 |
| S3 분리 저장의 이득(≈4시간) | S1의 context별 LoRA 8개로 (i) oracle (ii) 한 adapter에 순차 누적 (iii) 틀린 schema (iv) 합산 K=2·4·8(K^-0.5 정규화 포함) (v) 쓴 delta 코사인 행렬(LM Table 1식)을 잰다 | 노트북 GPU(또는 host) | oracle − 누적 ≥ 15pp(CDM Table 1: ROUGE-L 30.2 대 4~9의 방향), K=4 합산 하락의 재현. 반증: 누적 ≈ oracle |
| S4 loop 무해성(≈3시간) | TFL의 block-mode 감쇠 loop를 SmolLM2-135M·360M에 적용. 창 크기 n∈{2,3,4,6}, 위치 전체, K=2, 감쇠 계수 격자, KV 쓰기 켬. 일반 텍스트 PPL, HellaSwag·ARC 부분집합, S1 질문으로 평가 | host CPU 또는 GPU(추론만) | 성공: ΔPPL ≤ +1%인 창이 존재. 반증: 모든 창에서 악화 |
| S5 「더할 정보」 신호와 형성 틀(≈4시간) | S1 schema 위에 {중복 조각, 새 사실 조각, 정정 조각, 다른 context 조각}을 흘려 G·E·z 분포, 동화/조절 AUROC, E1(τ_cap) 유무에 따른 혼동 행렬, 형성 응답의 neighbor-label top-1/3을 잰다 | host CPU로 충분 | 성공: 동화/조절 AUROC ≥ 0.8이고 E1이 혼동 행렬을 개선. 반증: AUROC ≈ 0.5 |

- 의존: S2·S3·S5는 S1이 만든 schema를 재사용한다. S1과 S4는 독립이므로 병렬로 돌린다. 합계는 약 20시간이다(어림: 6+3+4+3+4).
- 비용: GPU 임대·유료 API 없음. 노트북(RTX 5070 Ti Laptop 12GB)과 host(Ryzen 7 255)만 쓴다. 가중치 내려받기는 spike 실행자가 하며 이 조사에서는 하지 않았다.
- 한계: 이 spike들은 장난감 세계에서의 일차 확인이다. P1의 세계 생성기(다른 조사 data-spec.md)가 정해지면 같은 절차를 그 세계에서 되풀이해야 한다.

### 10.3 소형 모델 보고 요약 (C8 전체)

- 소형(<1B)에서 직접 근거가 있는 부품: gradient 쓰기(TNN 117M, Locas 0.6B, CDM 0.5B), 누적 붕괴(CDM 0.5B), self-gating·routing(CDM Table 2·6·7, 0.5B·7B), 편집기 meta-학습(MEND 82\~139M), delta rule(FWP 40\~90M, TTT-EC 760M), 증강의 효과(P31, 사전학습 시점), 학습 없는 loop(TFL 0.6B), replay(LAMOL GPT-2 small), 병합·재시작(ReLoRA 60M\~350M).
- 없는 부품: hypernetwork(D2L·GA·T2L), 닫힌형 outer-product 쓰기(IP-TTT·MEMIT의 소형 편집), 판정 신호(Select-TTT·EM-LLM·Janus), 되묻기 선례, 재귀·depth 개조(RR·ETD·RRT·LayerSkip), Sleep식 공고화(ReCoLoRA).
- 즉 v0의 핵심 연결부(쓰기가 질문에 쓰임, 판정 분리, loop 개조)는 1B 미만 근거가 비어 있고 그래서 가장 위험한 가정 다섯 개가 그 자리에 있다.

## 11. 참고문헌 표

### 11.1 새 참고문헌. 날짜는 arXiv 최초 게재일(2026-12-03에 export.arxiv.org API로 확인, 공개 메타데이터). 코드 URL은 열람한 쪽에 적힌 것만 옮겼고 나머지는 「찾지 못함」이다. 확인 수준은 모두 본문 일부(§0.1)이고 예외를 따로 적었다.

| 번호 | 약칭 | 제목 | 저자·날짜 | URL | 코드 URL | 확인 수준 | 한 줄 요약 |
|---|---|---|---|---|---|---|---|
| A101 | D2L | Doc-to-LoRA: Learning to Instantly Internalize Contexts | Rujikorn Charakorn 외, 2026-02-13 | https://arxiv.org/abs/2602.15902 | 찾지 못함 | 본문 일부 | 문서→LoRA를 forward 1회(<1초)로 만드는 hypernetwork(309M). 메타학습 28.0B token. ≥2B |
| A102 | BLK | Understanding LoRA as Knowledge Memory: An Empirical Analysis | Seungju Back 외, 2026-03-01(v5 2026-07-29) | https://arxiv.org/abs/2603.01097 | 찾지 못함 | 본문 일부 | LoRA를 지식 저장고로: 용량·합성 data 형식·routing 오류 피해(Q9). 0.6B·1B 포함 |
| A103 | Locas | Locas: Your Models are Principled Initializers of Locally-Supported Parametric Memories | Sidi Lu 외, 2026-02-04 | https://arxiv.org/abs/2602.05085 | 찾지 못함 | 본문 일부 | 활성 상위 FFN 행을 복제해 초기화하는 병렬 GLU 분기. 0.6B에서 TempLoRA보다 작고 빠르고 비슷한 ppl |
| A104 | D2L-A | Doc-to-LoRA Analysis: Query Conditioning, Wrong Facts, and Distractor Interference | Jesper Derehag, 2026-11-23 | https://arxiv.org/abs/2611.30825 | 찾지 못함 | 본문 일부 | D2L adapter를 합산하면 문서 수에 따라 붕괴(K=8 F1 .200). 단일 저자 |
| A105 | OG | The Override Gap: A Magnitude Account of Knowledge Conflict Failure in Hypernetwork-Based Instant LLM Adaptation | Shuaizhi Cheng 외, 2026-04-26(v3 2026-11-22) | https://arxiv.org/abs/2604.23750 | 찾지 못함 | 본문 일부 | prior가 강할수록 adapter가 덮어쓰지 못한다(최강 사분위 정확도 16.3%). 불확실성 probe gating |
| A106 | CDM | Context Distillation as Latent Memory Management | Ziyang Zheng 외, 2026-05-27 | https://arxiv.org/abs/2605.28889 | 찾지 못함 | 본문 일부 | 문서별 독립 LoRA 증류는 0.5B에서 누적형 붕괴를 피한다. self-gating(첫 token 엔트로피) |
| A107 | LM | Latent Merger: Latent-Space Composition of Hypernetwork-Generated LoRAs | Yanlai Yang 외, 2026-11-24 | https://arxiv.org/abs/2611.33048 | 찾지 못함 | 본문 일부 | gradient LoRA는 직교, hypernet LoRA는 정렬. 고정 rank로 병합하면 N=5에서 22~30 대 oracle 66.8 |
| A108 | TempLoRA | With Greater Text Comes Greater Necessity: Inference-Time Training Helps Long Text Generation | Y. Wang 외, 2024-01-21(v3 2024-09-11) | https://arxiv.org/abs/2401.11504 | 찾지 못함 | 본문 일부(v3. v1·v2는 철회 공지) | 생성 중 chunk마다 LoRA를 학습하는 임시 모듈. 7B |
| A109 | PRAG | Parametric Retrieval Augmented Generation | Weihang Su 외, 2025-01-27 | https://arxiv.org/abs/2501.15915 | 찾지 못함 | 본문 일부 | 문서별 rank-2 FFN LoRA(재작성+QA 3개로 학습), top-k 합산. 최소 1B |
| S222 | IP-TTT | In-Place Test-Time Training | Guhao Feng 외, 2026-04-07 | https://arxiv.org/abs/2604.06169 | 찾지 못함 | 본문 일부 | W_down을 ΔW = ηV̂ᵀZ로 제자리 갱신(backprop 없음). 4B~14B |
| S223 | Select-TTT | Select-TTT: Query-Conditioned Selective Fast Weight Updates for In-Place Test-Time Training | Yue Wu 외, 2026-10-27 | https://arxiv.org/abs/2610.36794 | 찾지 못함 | 본문 일부 | 무관한 chunk 쓰기는 해롭다. query-CE로 쓰기 배수. 8B·4B |
| A110 | MEMOIR | MEMOIR: Lifelong Model Editing with Minimal Overwrite and Informed Retention for LLMs | Ke Wang 외, 2025-06-09(v4 2026-02-02) | https://arxiv.org/abs/2506.07899 | 찾지 못함 | 본문 일부 | residual memory+TopHash 활성 마스크로 편집을 분리·조건부 활성화. 15,000 편집, 7~8B |
| A111 | ISMF | Improving Sparse Memory Finetuning | Satyam Goyal 외, 2026-04-06 | https://arxiv.org/abs/2604.05248 | 찾지 못함 | 본문 일부 | Qwen-2.5-0.5B의 FFN 3층을 memory layer로 교체+healing. 정량표 없음, 학생 프로젝트 수준 |
| S224 | TTT-EC | Error Correction in Trained TTT Layers | Yuhe Hu, 2026-10-12(v2 2026-10-16) | https://arxiv.org/abs/2610.16268 | 찾지 못함 | 본문 일부 | 가산 쓰기는 같은 key의 이전 값을 못 지우고 delta rule은 지운다. 760M·1.3B. 단일 저자 |
| S225 | FWP | Linear Transformers Are Secretly Fast Weight Programmers | Imanol Schlag 외, 2021-02-22 | https://arxiv.org/abs/2102.11174 | 찾지 못함 | 본문 일부 | 선형 attention = fast weight. 용량 한계와 delta rule(식 24). 40M~90M |
| A112 | EN | Engram Neuron Inspired Adaptive Memorization for Lifelong Learning | Suiyang Jiang 외, 2026-10-10 | https://arxiv.org/abs/2610.14940 | 찾지 못함 | 본문 일부 | 이미지 분류 task-incremental. 언어모델 아님. Melete 직접 근거로는 약함(기록용) |
| A113 | P31 | Physics of Language Models: Part 3.1, Knowledge Storage and Extraction | Zeyuan Allen-Zhu 외, 2023-09-25(v3 2024-07-16) | https://arxiv.org/abs/2309.14316 | 찾지 못함 | 본문 일부 | 문장 그대로 외운 지식은 질문에 못 쓰이고(9.7%) 증강하면 96.6%. 소형 처음부터 학습 |
| A114 | TNN | Test-Time Training on Nearest Neighbors for Large Language Models | Moritz Hardt 외, 2023-05-29(v3 2024-02-02) | https://arxiv.org/abs/2305.18466 | 찾지 못함 | 본문 일부 | 질의마다 이웃 20~50개로 gradient 1회씩, 끝나면 원상 복구. GPT-2 117M에서 bpb −18% |
| A115 | GA | Generative Adapter: Contextualizing Language Models in Parameters with A Single Forward Pass | Tong Chen 외, 2024-11-08 | https://arxiv.org/abs/2411.05877 | 찾지 못함 | 본문 일부 | hidden outer-product 합을 forward만으로 LoRA꼴로. 정보 손실 큼(MSC 40.2 대 66.0). 7B |
| A116 | MEND | Fast Model Editing at Scale | Eric Mitchell 외, 2021-10-21(v2 2022-06-13) | https://arxiv.org/abs/2110.11309 | 찾지 못함 | 본문 일부 | gradient를 변환하는 meta-학습 편집기. BART-base 139M·distilGPT-2 82M에서 ES 0.86~0.98 |
| A117 | MBC·Arrow | Towards Modular LLMs by Building and Reusing a Library of LoRAs | Oleksiy Ostapenko 외, 2024-05-18 | https://arxiv.org/abs/2405.11157 | 찾지 못함 | 본문 일부 | LoRA 라이브러리에서 SVD prototype으로 학습 없이 routing(Arrow). Phi-2 2.8B 이상 |
| A118 | UPP | Is Fine-tuning Needed? Pre-trained Language Models Are Near Perfect for Out-of-Domain Detection | Rheeya Uppaal 외, 2023-05-22 | https://arxiv.org/abs/2305.13282 | 찾지 못함 | 본문 일부 | 사전학습 embedding Mahalanobis로 도메인 밖은 거의 완벽, 같은 domain·다른 class는 AUROC 0.550 |
| A119 | GRAB | Prompt-Based Abstention Fails Under Misleading Context: A Controlled Study of Small Frozen RAG Models | Yohanes Andre Setiawan, 2026-08-23(v2 2026-11-12) | https://arxiv.org/abs/2608.22228 | 찾지 못함 | 본문 일부 | prompt 기권은 「충분성」 검사일 뿐 충돌 검사가 아니다. 3.8~8B. 단일 저자 |
| A120 | 2G | Second Guess: Detecting Uncertainty Through Abstention and Answer Stability in Small Language Models | Ashwath V. Aravindan 외, 2026-05-25 | https://arxiv.org/abs/2605.25394 | 찾지 못함 | 본문 일부 | 「I don't know」 선택지를 더해 답이 바뀌면 기권, Composite Risk. 2B~8B |
| A121 | BAG | Clarify, Abstain or Answer? Strategising in Conversation with Belief-Augmented Generation | Joris Baan 외, 2026-05-25(v2 2026-09-07) | https://arxiv.org/abs/2605.25831 | 찾지 못함 | 본문 일부 | belief state 엔트로피로 직접 답·되묻기·기권 선택. 7~14B |
| A122 | LayerSkip | LayerSkip: Enabling Early Exit Inference and Self-Speculative Decoding | Mostafa Elhoushi 외, 2024-04-25(v4 2024-10-18) | https://arxiv.org/abs/2404.16710 | 찾지 못함 | 본문 일부 | layer dropout+early-exit loss. 학습 없는 중간 층 exit은 파국(1B ppl 2.2e5) |
| A123 | ReCoLoRA | ReCoLoRA: Spectrum-Aware Recursive Consolidation for Continual LLM Fine-Tuning | Wentao Lu, 2026-07-04 | https://arxiv.org/abs/2607.07719 | https://github.com/bhqy666/ReCoLoRA (초록에 적힘) | 본문 일부 | 과제 경계마다 slow+residual+fresh fast로 재분해. TaskBank oracle = 망각 0 상한. 7~8B GLUE, 단일 저자 |
| A124 | LAMOL | LAMOL: LAnguage MOdeling for Lifelong Language Learning | Fan-Keng Sun 외, 2019-09-07(ICLR 2020) | https://arxiv.org/abs/1909.03329 | https://github.com/jojotenya/LAMOL (초록에 적힘) | 본문 일부 | LM이 스스로 pseudo-sample을 생성해 replay. GPT-2 small, multitask 상한의 2~3% 안 |
| A125 | ReLoRA | ReLoRA: High-Rank Training Through Low-Rank Updates | Vladislav Lialin 외, 2023-07-11(v4 2023-12-10) | https://arxiv.org/abs/2307.05695 | github.com/guitaricet/relora (각주에 적힘) | 본문 일부 | LoRA를 합치고 재시작(optimizer 부분 reset+jagged lr). 60M~1.3B 사전학습 |
| A126 | ROME | Locating and Editing Factual Associations in GPT | Kevin Meng 외, 2022-02-10(v5 2023-01-13) | https://arxiv.org/abs/2202.05262 | https://rome.baulab.info/ (초록에 적힘) | 본문 일부 | causal tracing으로 mid-layer MLP 위치를 찾고 W_proj를 rank-one으로 편집. GPT-2 XL·GPT-J |
| A127 | KN | Knowledge Neurons in Pretrained Transformers | Damai Dai 외, 2021-04-18(v2 2022-03-10) | https://arxiv.org/abs/2104.08696 | https://github.com/Hunter-DDM/knowledge-neurons (초록에 적힘) | 본문 일부 | integrated gradients로 사실당 FFN 뉴런 약 4개를 찾는다. BERT-base 110M cloze |
| S226 | ART-survey | A Survey of Adaptive Resonance Theory Neural Network Models for Engineering Applications | Leonardo Enzo Brito da Silva 외, 2019-05-04 | https://arxiv.org/abs/1905.11437 | 찾지 못함 | 본문 일부(§2 Alg 1·ART1·ART2·Fuzzy ART·Gaussian ART) | vigilance test로 기존 category를 고치거나 새로 만든다. 서베이라 원전(Carpenter–Grossberg)은 2차 |
| N40 | CLS-2016 | What Learning Systems do Intelligent Agents Need? Complementary Learning Systems Theory Updated | Dharshan Kumaran, Demis Hassabis, James L. McClelland, Trends in Cognitive Sciences 20(7):512–534, 2016 | https://web.stanford.edu/~jlmcc/papers/KumaranHassabisMcClelland16FinalMS.pdf (저자 사전 인쇄본, DOI 10.1016/j.tics.2016.05.004) | 해당 없음 | 본문 일부(사전 인쇄본 p.1\~2·4·6\~7·12\~14·16·38) | 해마(빠름·사례)와 신피질(느림·구조) 상보 체계, 교차 replay, 일치 정보의 빠른 통합 |
| N41 | SLIMM | How schema and novelty augment memory formation | Marlieke T.R. van Kesteren, Dirk J. Ruiter, Guillén Fernández, Richard N. Henson, Trends in Neurosciences 35(4):211–219, 2012 | https://www.mrc-cbu.cam.ac.uk/personal/rik.henson/personal/VanKesterenEtAl_12_TINS_schema_novelty_memory.pdf (DOI 10.1016/j.tins.2012.02.001) | 해당 없음 | 본문 일부(p.211~218) | 일치는 mPFC가 직접 신피질 강화, 불일치는 MTL이 새 instance, 중간은 부호화 최악 |
| N42 | S&B-2019 | Prediction Error and Memory Reactivation: How Incomplete Reminders Drive Reconsolidation | Sinclair & Barense, Trends in Neurosciences 42(10), 2019 | https://pubmed.ncbi.nlm.nih.gov/31506189/ (저자 preprint https://barense.psych.utoronto.ca/wp-content/uploads/2019/08/TiNS_final_preprint.pdf, 열지 못함) | 해당 없음 | 2차 출처(검색 결과 요약만) | 약한 재활성은 불안정화 안 하고 중간은 갱신, 큰 예측 오차는 새 기억이라는 비단조 가소성 |

### 11.2 이미 저장소 catalog.tsv에 있는 항목 (이번에 읽은 수준)

| ID | 약칭 | 이번에 읽은 수준 | 쓰인 곳 |
|---|---|---|---|
| A65 | T2L | 본문 일부(§3, §5.4, Table 2, App F·H) | §2.2 |
| A46 | O-LoRA | 본문 일부(§2\~4, Table 2\~5) | §2.2 |
| A42 | SMF | 본문 일부(§3~6, App A) | §2.3, §9.5 |
| A45 | SEAL | 본문 일부(§3\~5, Table 1\~3, App B) | §3 |
| A66 | Cartridges | 본문 일부(§1~5, App A) | §2.2, §3 |
| A48 | CaLLM | 본문 일부(§1~5, App B) | §2.4, §4 |
| A58 | CN-DPM | 본문 일부(§2\~4, App A\~C·I\~J) | §2.4, §4, §8 |
| A60 | EM-LLM | 본문 일부(§1~4, App D.1) | §4, §8 |
| A57 | Janus | 본문 일부(§1\~3, App A\~B) | §3.5, §4 |
| A16 | TFL | 본문 일부(§1~3, Table 2·3·6·7, App G·N·P) | §6 |
| A17 | ALM | 본문 일부(§1~4, App A) | §6 |
| A87 | MEMIT | 본문 일부(§1~5, App B·F) | §2.3, §4 |
| A09 | MoR | 본문 일부(§2\~5, App A\~B, Table 3·4·6·9) | §6 |
| A08 | MoD | 본문 일부(§1~5) | §6 |
| A13 | RR | 본문 일부(§1~5, App C·E) | §6 |
| A14 | ETD | 본문 일부(§1\~5, App D\~E) | §6 |
| A15 | RRT | 본문 일부(§1~3.7, App J·K) | §6 |
| N07 | Gershman 2017 | 본문 일부(저자 공개 PDF 사본 p.1·5·7·10·12\~14·16·19\~21). eLife 웹 페이지는 접근 실패 | §8 |

- catalog.tsv의 N04 「Prediction error and reconsolidation」이 Sinclair & Barense 2019와 같은 문헌인지는 확인하지 못했다.
- catalog.tsv의 N13(van Kesteren 외 2013 「Differential roles for medial prefrontal and medial temporal cortices in schema-dependent encoding」)은 이번에 읽은 SLIMM(2012)과 다른 논문이다.

## 12. 확인하지 못한 것 · 결정 요청 · 한계

### 12.1 확인하지 못한 것 (「찾지 못함」과 「명시 없음」을 구분)

| 항목 | 상태 |
|---|---|
| 1B 미만에서 hypernetwork(D2L·GA·T2L), 닫힌형 outer-product 쓰기(IP-TTT·MEMIT), 판정 신호(Select-TTT·EM-LLM·Janus), 되묻기·기권, 재귀·depth 개조(RR·ETD·RRT·LayerSkip), Sleep식 공고화(ReCoLoRA)의 보고 | 찾지 못함 |
| ROME·MEMIT의 소형(<1B) 편집 평가 | 찾지 못함(causal trace만 GPT-2 Medium·Large, ROME App B.3) |
| IP-TTT의 continual training에 쓴 token 수 | 열람한 쪽에서 명시 없음 |
| CaLLM의 모델 크기, ETD mid-training의 비율 표기 | 열람한 쪽에서 명시 없음·불명확 |
| 평균 은닉 상태의 쏠림(anisotropy)이 key 분리를 해친다는 주장 | 이번에 확인하지 못함(미확인). 근거로 쓰지 않았다 |
| Sinclair & Barense 본문, Tse 2007·2011, McClelland 2013, Rumelhart–Norman, Piaget, ACh 이론 | 미확인(직접 열람 못함) |
| 코드 열람 | 0건. 하이퍼파라미터 기본값 등 구현 세부는 논문 본문 기준 |
| 처리량·지연(노트북 TFLOPS, 대역폭) | 실측 없음. 다른 조사(base-env-compute.md)의 어림과 내 가정을 썼다. P1-T04가 실측 |
| SmolLM2 수치 | 모델 카드는 135M-8k 변형의 값이다. Instruct·다른 revision은 다르다(공개 페이지) |
| 표 전체 | 수치는 열람한 쪽에 적힌 것만 옮겼다 |

### 12.2 결정 요청 (결정이 필요한 것)

| ID | 결정 | 권고(제안) | 이유·연결 |
|---|---|---|---|
| D-RC-1 | v0 운반체(carrier) 기본값 | 전층 FFN down-proj rank-8 LoRA를 기본으로 하고 S1 결과로 바꾼다. HOPE의 NMM 파라미터와의 대응은 다른 조사(hope-sleep-sources.md)·P1-T17의 재현 수준표 뒤에 맞춘다 | §9.1, §9.4. 층·행렬 선택은 근거 없는 제안 |
| D-RC-2 | 쓰기 증강의 출처 | (a) 규칙 증강(권장). (b) 소형 모델 자기 생성은 1.7B 이상에서만 | §3.5(f). 기반 크기 D-55와 연결. 어느 쪽이든 Transformer 군에도 같은 증강 예산을 장부에 적을지 정해야 한다 |
| D-RC-3 | 판정 임계값 3개(τ_f, τ_G, τ_z)와 확장 E1(τ_cap) 허용 여부 | 허용. roadmap T20의 「두 신호의 임계값」을 「두 신호(정합 f·G, 예측 오차 z)에 임계값 3개」로 읽는다 | §4.8. 임계 수는 늘지만 정합 신호가 둘이기 때문 |
| D-RC-4 | 사용자의 「depth도 적고」 | v0는 깊이를 줄이지 않고 어려운 경우에 계산을 더한다. 상한 문구는 「계산량의 순서」까지 | §6.3. 학습된 depth-skip은 문헌상 10^9~10^10 token이라 P1에 넣지 않는다 |
| D-RC-5 | 기반 크기와 spike 순서 | S1~S5를 135M·360M에서 먼저 하고 R1이 반증되면 1.7B를 병행한다 | §10.2, D-55 |
| D-RC-6 | 다른 조사(data-spec.md)에 요청할 데이터 항목 | 관측 형식에 context cue span, 이웃 context(같은 구조·다른 조건), 정정 조각 표지, 같은 표면·다른 표면 질문 쌍, 훈련·dev·test world 분리(nonce·template·구조 파라미터) | §4.2 K4, §9.3, S2·S5 |

### 12.3 계획 문서가 이 조사에서 가져갈 것

- 가져갈 것: §9의 v0 사양(운반체·byte·처리 순서·비용식·학습 규모), §10.1 시험표와 실패 해석, §10.2 spike 5개와 §9.5 전환 조건, §12.2 결정 요청 6개.
- 계획 작성자의 방향 E(「소형 pretrained decoder에 빠른 가중치를 얹고 schema = context별로 따로 떼어 저장하는 변화량」)를 반증하는 문헌은 찾지 못했다. 다만 부품별 근거만 있고 소형 결합 전체의 근거는 없다.
- roadmap에 대한 보강·수정 제안:
  - (a) T21의 r=2 짧은 적응 학습은 문헌 규모의 1% 이하라 효과를 기대하지 않는다. 「순서만」 상한을 유지한다.
  - (b) T20의 임계값을 3개로(§12.2 D-RC-3).
  - (c) 원능력 probe에서 MMLU·TriviaQA·GSM8K를 빼고 PPL·KL·상식 4종을 쓴다(§7.4).
  - (d) `mel-nostore`의 형성 경우 정의와 예산 일치 규칙을 T03에 명시한다(§9.4).
  - (e) Sleep 뒤 store 항목의 처리(consolidated 표지·이중 적용 검사)를 T18·T19에 적는다(§7.3).
- 다른 조사(agent-backends.md, hope-sleep-sources.md, data-spec.md, base-env-compute.md)와 겹치는 곳: 처리량·메모리는 base-env-compute.md의 어림을 빌렸고(§3.4, §9.3), 세계 생성기 요구는 data-spec.md에 넘기며(D-RC-6), Sleep·HOPE 세부는 hope-sleep-sources.md에 맡겼다.

### 12.4 작업 기록

- 시작 2026-12-03 01:07. 문헌 읽기는 alphaXiv 본문 일부 방식으로 52편, 검색 요약 1편. 코드는 열지 않았다. 가중치는 내려받지 않았다. 모델 호출(claude·codex·agy)·유료 API·GPU·클라우드는 쓰지 않았다. 저장소와 worktree는 읽기만 했다.
- 계산은 계산 스크립트(읽기 전용 산수)로 했다. 중간 노트는 이 저장소에 두지 않았다.

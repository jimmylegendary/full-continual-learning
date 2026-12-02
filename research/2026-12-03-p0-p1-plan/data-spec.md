# 조사 기록: 정보 D와 과제 Q의 생성 명세, 평가 규약, 통계 (2026-12-03)

**상태 라벨:** 이 기록은 2026-12-03의 조사 기록이다. 문헌에서 옮긴 것은 **LITERATURE**(확인 수준을 항목마다 적었다), 설계 제안은 **PROPOSAL**, 수치 어림은 **ESTIMATE**다. 구현, 학습, 실험은 없다(**NOT RUN**). 계획 문서 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)와 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)가 이 기록의 절을 번호로 가리킨다. 색인은 [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md)에 있다.

작성: 2026-12-03. 상태: PROPOSAL (모든 값과 절차는 설계 제안이다). 실행·구현·측정은 NOT RUN이다. 짝 파일: data-examples.md (손으로 만든 실제 예시).

근거 표기: 저자 보고(LITERATURE)와 제안(PROPOSAL)을 구분했다. 「어림」은 계산식을 붙인 내 추정이다. 대괄호 [자리표시자]는 dev pilot으로 정해 봉인할 값이다.

## 한눈에 보기

1. 한 생성기가 지어낸 세계를 만든다. 같은 세계를 관측 조각 열(렌더링 가)과 문서(렌더링 나)로 렌더링한다. 문장은 템플릿으로만 만든다(현대 LLM이 다듬지 않는다).
2. 구조 family는 둘이다. F1 역할-결과 규칙표(이전 suite S-A family 1을 이어받음), F2 보고선 상속(이전의 순서 추론 후보를 대체). 순서 추론은 F3로 내려 held-out 낯선 구조에만 쓴다(3.1, 7.2).
3. 과제는 4종(recall, combine, revise, transfer)과 되묻기 문항(unknown)이다. 모든 문항의 정답, 근거 문장, 오답 유형, 경우 표지(동화·조절·형성)는 evaluator만 갖는다(5, 6).
4. 헤드라인 readout은 선택지 없는 생성 + 결정론 매칭이다. 선택지를 주는 선택 모드는 보조다. 근거: 선택지만으로 맞히는 shortcut(Answer Matching 논문)과 135M의 생성 불안정(8.1).
5. 135M급이 풀 수 있는 난이도는 가정하지 않고 gate로 확인한다. 근거 조각만 준 oracle 천장이 [theta_ceil] 미만인 (하위유형, 난이도) 칸은 그 기반의 헤드라인에서 빼고 진단으로 보고한다(5.7).
6. 분량 칸(in 0.25W, near 0.85W, over 2W~8W)은 같은 세계의 앞부분을 잘라 만든다(nested prefix). 같은 근거 문항이 모든 칸에 남아 분량 효과만 따로 보인다(5.8). W=8192는 SmolLM2-135M/1.7B-Instruct의 HF config 값이다(2.3).
7. 통계 단위는 world다. 모든 arm이 같은 world를 받는 쌍 비교, world를 다시 뽑는 cluster bootstrap, Holm, pilot 분산으로 세계 수 결정(9). 봉인 seed는 manifest hash에서 파생해 「봉인이 먼저」를 암호학적으로 강제한다(9.6).
8. 가장 큰 불확실성: (가) 135M이 combine·revise 전파·transfer를 근거만으로도 못 풀 수 있다. (나) 템플릿 문체가 단조로워 compaction과 agent가 실제보다 쉬울 수 있다. (다) 렌더링 효과와 규칙 진술 효과가 기본 묶음에서 섞인다(3.6).
9. 계획 문서가 가져갈 것: 12절의 규모 표(세계 수·분량·문항 수), 9.6의 manifest 목록, 파일 계약(부록 A), 결정 후보 5개(13절).
10. 이전 설계를 이어받은 것과 바꾼 것은 1절의 표에 이유와 함께 적었다.

## 1. 이어받은 것과 바꾼 것

이전 설계: docs/18 §3(시험 재료), §3.7(생성기를 키우는 법), §7.2(판정 형식), docs/08 §7, 2026-11-18판 suite S-A(git d8f5ccd, docs/18 §5.0·§5.1), research/2026-11-22-ali-abc-evaluation.md §3\~§5, research/2026-12-02-roadmap-restructure/materials.md §3\~§4.

| 항목 | 이전 설계의 위치와 내용 | 이번 명세 | 이유 |
|---|---|---|---|
| nonce 어휘, 결정론 재생, evaluator 전용 oracle | docs/18 §3.1 §3.6, d8f5ccd §5.0 | 유지 | 사전 지식과 누수를 막는 기본 장치 |
| D와 Q의 분할 | Q는 D와 다른 paraphrase와 어휘(docs/18 §3.6) | 유지하고 template bank를 split 단위로 올림(7.1) | CLUTRR 부록 1.3: 같은 placeholder를 train과 test에 쓰면 text 모델이 graph 모델만큼 나옴 |
| world 크기 | 항목 24개 + checkpoint 7개(d8f5ccd §5.1) | 변경: 분량 축에 맞춰 context 수를 늘림. 마지막에 과제만 준다(TR-1B). checkpoint probe는 P1의 fork probe로만 씀(8.3) | TR-1B 프로토콜이 「마지막에 과제」(docs/20 §5.2) |
| 구조 family 1 | 역할-결과 규칙 세계(docs/18 §3.2) | 유지(F1). 바인딩, 규칙 수정, 구멍 칸을 더함(3.2) | combine, revise, unknown을 만들려면 필요 |
| 구조 family 2 | 순서 추론 후보(d8f5ccd §5.1, D-03 (b), docs/18 §3.2) | 변경: F2 = 보고선 상속. 순서 추론은 F3로 내려 held-out | 순서 추론은 combine의 근거 수와 revise의 전파를 정의하기 어렵다. 상속은 hops, 전파, 예외(own badge)가 한 규칙에서 나오고 StateMemBench의 sequence error에 대응한다(2.1) |
| 과제 종류 | 4종(docs/18 §3.4) | 유지 + unknown(되묻기) 추가 | D-65 추천 (b), docs/20 CORE-5 (c) |
| 분량 단계 | in 0.25W, near 0.85W, over 2W/4W/8W(docs/18 §3.3) | 유지 + nested prefix(5.8) | 분량 효과와 문항 내용을 분리 |
| 방해 조각 | 무작위 filler 금지(docs/18 §3.7) | 유지: 방해는 같은 family의 다른 context(4.3) | RULER의 hard distractor, CLUTRR의 noise 3종 |
| 답 형식 | 필드 형식(자유 서술 병행)(docs/18 §3.5) | 변경: 생성 모드(헤드라인) + 선택 모드(보조) + 오답 유형 사전(8.1) | 선택지 shortcut, 135M의 생성 불안정, StateMemBench의 closed pool |
| 응답 범주 | 정답, 오답, 형식 실패, 보류, 불가, INVALID(docs/18 §3.5) | 유지. 보류를 appropriate와 spurious로 나눔(8.1) | 답 가능 문항에서의 보류와 불가 문항에서의 보류는 다른 일 |
| 바닥과 천장 | base, oracle, trivial baseline(docs/18 §3.5) | 유지 + oracle-min, oracle-conflict, oracle+k, choice-only 분류기(5.7, 7.3) | 천장도 100%가 아닐 수 있다(KUP Table 7: oracle passage에도 옛 값 25.5%) |
| 통계 | world 단위, paired bootstrap, 형식 A~E(docs/18 §7.2) | 유지 + 값을 정하는 공식, manifest 목록, 봉인 seed 파생(9) | 구현자가 그대로 따를 수 있게 |
| 무관 질문의 회귀 | checkpoint마다 무관 질문 1개(d8f5ccd §5.1) | 변경: 반사실 stream 쌍으로 간섭을 잼(8.4) | 무관 질문 한 개는 어떤 context가 방해했는지 모른다 |
| 렌더러 | 템플릿, 현대 LLM으로 다듬지 않음(docs/18 §3.2 (b), §12.3) | 유지 | FictionalQA, StateMemBench는 GPT-4o와 sonnet-4.6으로 렌더링한다. 우리는 누수 경로를 막으려고 쓰지 않는다 |
| world 수 | dev 10/20/40, sealed 40/80/160(docs/18 §8.2) | 유지. 한 world가 분량 칸과 렌더링 칸을 모두 낸다(12절) | 쌍 비교 단위를 하나로 |
| 조각 길이 | 평균 100 token(docs/18 §8.3) | 변경: 관측 조각 약 20\~40, 문서 약 100\~200 token (어림, 3.5) | 예시 실측 어림. 행렬은 렌더링별로 다시 계산해야 한다 |

## 2. 선례 조사 (D1)

### 2.1 읽은 것과 확인 수준

읽은 방법: alphaXiv의 answer_pdf_queries(질문과 관련 높은 쪽을 발췌해 돌려준다)와 get_paper_content. 아래 「위치」는 내가 실제로 본 절과 쪽이다. 발췌이므로 확인 수준은 「본문 일부」다. 논문 전체를 읽은 것이 아니다. 읽지 못한 절은 「명시 없음」이 아니라 「읽지 않음」이다.

| 선례(catalog) | 판 | 본 위치 | 확인 수준 |
|---|---|---|---|
| FictionalQA (S192) | arXiv 2506.05639v2 (2026-03-02) | §2.2, §3(쪽 4\~5), §3.1 분할(쪽 5\~6), 부록 A 한계(쪽 16), 부록 D.1\~D.6(쪽 25\~28) | 본문 일부 |
| LongMemEval (S29) | 2410.10813v2, ICLR 2025 | Table 1(쪽 3), §3.1\~§3.3(쪽 4\~5), 부록 A.1\~A.4(쪽 18\~20), Table 6(쪽 21), Fig 14(쪽 28) | 본문 일부 |
| MemoryAgentBench (S30) | 2507.05257v4, ICLR 2026 | §3.1\~§3.3(쪽 5\~7), Table 3(쪽 8), §4.3.4 Table 5(쪽 10), 부록 B.4(쪽 20), Table 6(쪽 21), 부록 K.2 Table 19(쪽 33) | 본문 일부 |
| StateMemBench (S178) | 2608.19652v1 | §3.2\~§3.3(쪽 3), §4.1\~§4.3(쪽 3\~4), Table 5\~6(쪽 7), 부록 C(쪽 12), D.5\~D.6(쪽 14) | 본문 일부 |
| BABILong (S190) | 2406.10149v2, NeurIPS 2024 D&B | §2(쪽 3), Table 1, 한계(쪽 10), 부록 Table 5(쪽 21), 부록 N(쪽 31~33) | 본문 일부 |
| KUP (S197) | 2504.12523v1 | §2.1\~§2.2(쪽 2\~4), §4.1(쪽 6\~7), §5 Table 5, 7(쪽 7\~8), 부록 Table 11 | 본문 일부 |
| CLUTRR (S214) | 1908.06177v2 | §3.1\~§3.5(쪽 2\~6), §4.3 Table 2(쪽 7\~8), 부록 1.2\~1.3(쪽 13) | 본문 일부 |
| RULER (S184) | 2404.06654v3, COLM 2024 | §3\~§4(쪽 3\~6), Fig 2\~3(쪽 8), 한계(쪽 10), 부록 B(쪽 18), Table 14\~15(쪽 26) | 본문 일부 |
| SmolLM2 (A89) | 2502.02737v1 + HF 공개 페이지 | 논문 §4.6, §6(쪽 6, 9), 부록 G(쪽 24). HF config.json(135M-Instruct, 1.7B-Instruct)과 135M-Instruct 모델 카드(WebFetch 요약) | 논문 본문 일부, 공개 페이지 |
| Answer Matching (S215) | 2507.02856v1 | §2 Fig 3(쪽 4\~5), §3.1(쪽 7), 부록 D(쪽 24\~25, 30) | 본문 일부 |
| Surface Form Competition (S216) | 2104.08315v9 | §3.2(쪽 4), Table 2(쪽 6), §6(쪽 9) | 본문 일부 |

읽지 않음: TOFU(S194), Chang 외 fictional knowledge(S193), FictionalQA 외 지어낸 지식 자료의 세부. catalog 메타데이터 수준만 안다.

### 2.2 선례별: 가져올 설계 요소와 피할 함정 (각 항목은 저자 보고 또는 내 제안임을 표시)

| 선례 | 가져올 요소 | 피할 함정과 이 명세의 대응 |
|---|---|---|
| FictionalQA | (저자 보고) seed event -> fictsheet(구조화 사실표) -> 여러 style의 문서 -> Q&A의 단계(§3). 같은 사실을 news, social, encyclopedia, corporate, blog로 렌더링(부록 D.4). 문항을 「정보 없이(blind) 못 푸는가」와 「문서를 주면(informed) 푸는가」로 거른다(§3, 부록 D.5). 합성 문서의 split을 event, document, style 세 기준으로 나눈다(§3.1). 복합 key로 모든 단계를 잇는다(D.1). (제안) 우리의 잠재 구조 -> 렌더링 2종, `base`(blind) 와 oracle(informed), template split, 문장 id가 이 세 가지에 대응한다 | (저자 보고) 모든 단계에 GPT-4o를 썼다. 우리는 렌더링에 LLM을 쓰지 않는다. (저자 보고) MCQ를 사후 변환해 「쉽게 지워지는 오답」이 생겨 chance 이상이 나온다(부록 A, 쪽 16). 우리는 선택지를 생성기가 처음부터 유형을 붙여 만든다(5.1). (저자 보고) 질문이 단순 연관 span에 치우친다(부록 A). 우리는 과제 4종으로 보완한다. (저자 보고) 7500개 중 3036개만 blind 필터 통과(부록 D.5). 우리 nonce 세계는 필터 손실이 없지만 `base`로 검증한다 |
| LongMemEval | (저자 보고) 시간순 세션 + 마지막 질문, 세션 수로 길이를 늘리는 haystack(§3.1~§3.2). 5개 능력 중 knowledge updates와 abstention(원 질문 30개를 false-premise로 바꿈)(§3.2). 근거가 최대 6개 세션에 흩어짐(부록 A.3). (제안) 우리의 세션 투입, 길이 사다리, unknown | (저자 보고) 정답 판정에 GPT-4o judge. knowledge-update는 「옛 값이 같이 있어도 최신 값이 있으면 정답」(부록 A.4 Fig 10). 우리는 프로그램 매칭이고 옛 값이 섞이면 format_fail이다(5.1). (저자 보고) 근거 위치가 세션 앞쪽에 치우침(부록 Fig 9c). 우리는 위치 band를 층화한다(5.8). (저자 보고) 증거 세션의 약 70%를 사람이 고침. 템플릿이라 해당 없음 |
| MemoryAgentBench | (저자 보고) FactConsolidation: MQuAKE의 옛 사실과 새 사실 쌍을 번호 순서로 이어 6K, 32K, 64K, 262K token 문맥을 만듦(§3.1). 한 문맥에 질문 100개를 붙여 비용을 나눔(§3.3). chunk를 순서대로 「기억하라」고 주는 프로토콜(§3.3). (저자 보고) GPT-4o는 single-hop 60/ multi-hop 5, o4-mini는 6K에서 100/80이고 32K에서 61/14(Table 3, 5). (제안) world당 문항 pool, 세션 투입, 길이에 따른 multi-hop 급락을 combine 난이도 칸의 예측으로 씀 | (저자 보고) 「새 사실은 번호가 크다」는 guardrail을 프롬프트에 줌(§3.3). 우리는 시간 표시([Day n])만 주고 「최신을 쓰라」는 지시를 넣지 않는다. 지시 문구는 모든 arm에 같은 한 줄로 고정한다. (저자 보고) SubEM(부분 문자열 포함) 채점은 여러 값을 나열해도 맞다 할 수 있다. 우리는 「집합 배타 포함」으로 막는다(5.1). (저자 보고) 원자료가 실제 지식(MQuAKE)이다. nonce 세계는 이 경로가 없다. 대신 「사전 지식과의 충돌」은 못 잰다(한계, 13절) |
| StateMemBench | (저자 보고) 시나리오를 기호 사건 프로그램으로 만들고 정답을 프로그램 replay로 계산한 뒤 LLM이 렌더링(§4.1, §4.3, 부록 D.6). 실패 유형을 정책 불일치로 정의: status, salience, sequence, compound, anti-trap(§4.1). closed pool: 정답, drift(옛 값) 답, 중립 오답 3\~4개(§4.3). 짧은 길이(약 3k token)와 긴 길이(7\~15k token)에서 같은 probe 구조(§4.3, 부록 C). anti-update probe(나중 언급이 비권위인 경우)(부록 C). (제안) F1 규칙 수정 = status, F2 재배선 전파 = sequence, anti 문장 = anti-trap. 정답과 오답 유형을 렌더링 전에 계산 | (저자 보고) 렌더링을 sonnet-4.6이 함. 우리는 템플릿. (저자 보고) 난이도를 LLM reader 정책으로 정의하고 reader가 gold를 2/3 이상 회수하는 시나리오만 남김(부록 D.6). 우리는 모델 응답으로 문항을 고르지 않는다. 대신 칸(cell) 단위 gate만 쓴다(5.7). (저자 보고) free-form 응답을 judge가 pool로 매핑. 우리는 결정론 매칭 |
| BABILong | (저자 보고) bAbI 사실을 PG19 배경 문장 사이에 균등 삽입(§2, 부록 N.3). 과제마다 근거 사실 수와 방해 사실 수를 표로 보고(Table 1). 배경 없는 0K에서도 과제별 정답률이 다름(Table 1: QA1 99, QA3 38, QA7 28). (저자 보고) 137M GPT-2 계열 RMT는 미세조정 뒤에 푼다(Fig 1, 결론). (제안) 문항 메타데이터에 근거 수와 방해 수를 넣고, 배경 없는 oracle 천장을 과제별로 먼저 잼 | (저자 보고) 어휘가 작아 미세조정 모델이 사실 문장을 배경과 token 수준에서 구분한다(한계, 쪽 10). 우리 배경은 같은 lexicon과 template을 쓰는 다른 context라 이 구분이 없다. (저자 보고) 배경 텍스트가 같은 개체를 언급해 간섭이 생긴다(부록 N.2). 우리는 간섭을 의도하고 기록한다(lure 쌍). (저자 보고) 3개 사실 과제는 배경 없이도 어렵다(Table 1) -> combine은 hops 2부터, 3은 선택 |
| KUP | (저자 보고) 옛 사실 f_old와 새 사실 f_new 쌍 + 사건 순서에서 문서를 만듦(§2.1). 평가를 직접 probe(MCQ: update vs distractors, update vs old)와 간접 probe(list 질문)로 나눔(§4.1). 연속 사전학습 모델은 옛 값을 더 고른다(Table 5, 7). oracle passage를 줘도 옛 값을 따르는 응답 25.5%(Table 7, RAG oracle). (제안) revise 선택지를 stale 포함/미포함 두 변형으로 둠. 전파 문항 = 간접 probe | (저자 보고) 모델의 파라미터 지식에 옛 사실이 있어야 한다(옛 사실 검증으로 30% 탈락, 쪽 4). nonce 세계는 이 조건이 없다(한계). (저자 보고) 문서가 GPT-4o 합성이다. 템플릿은 문체가 단조롭다(한계). 천장이 100%가 아닐 수 있다 -> oracle-conflict를 천장으로 따로 잼 |
| CLUTRR | (저자 보고) kinship graph -> 목표 사실 -> backward chaining으로 k개 근거 -> 템플릿 + 크라우드 paraphrase(§3.1~§3.3, Fig 2). hold-out 3종: 문장 paraphrase, 논리 clause 조합, 더 긴 clause 길이(§3.5). 노이즈 사실 3종: irrelevant(한 끝점 공유), supporting(두 끝점이 경로 위), disconnected(§3.5, Fig 4). 질문을 관계 분류로 둬 답이 질문에 새지 않게 함(§3.4). 이름은 300개 이름에서 뽑은 placeholder(§3.4). 부록 1.3: train과 test가 같은 placeholder면 text 모델이 graph 모델에 맞먹음. (제안) 우리 방해 조각 분류와 held-out 구성(규칙표, family)의 근거 | (저자 보고) 이름에 성별 cue가 있어 text 모델이 이용한다(§4.3 노이즈 결과 해석). 우리는 대명사와 성별 cue를 쓰지 않는다(3.4). (저자 보고) paraphrase 다양성이 낮다(bigram Jaccard 0.0385는 크라우드 쪽, 우리 템플릿은 더 낮다). 템플릿 은행 크기와 분할로 다루되 한계로 명시(13절) |
| RULER | (저자 보고) variable tracking: 변수 X1=값, X2=X1 ... 연쇄(chain 수, hop 수가 난이도)(§3.2). NIAH 변형: 다중 key hard distractor, 다중 value, 다중 query(§3.1). effective length = 임계 점수를 넘는 최대 길이(§4). 길이가 늘면 context를 베끼거나 파라미터 지식에 기대는 경향(§4). 위치 제어 없음(한계). (제안) F2 combine의 깊이 d와 chain 수 매개변수, 임계를 사전에 지정하는 「무너짐」 정의 | (저자 보고) 모델이 주장한 길이와 실효 길이가 다르다(§4). 135M의 W=8192(config)가 실효 한도가 아닐 수 있다 -> oracle + filler 사다리로 W_eff를 재고 보고(5.7). (저자 보고) 위치 제어 없음 -> 우리는 band와 위치 층화 |
| SmolLM2 | (저자 보고) 1.7B는 context를 2K에서 8K로 늘림(RoPE 값 130K)(§4.6, 쪽 6). 135M과 360M은 같은 구조에 GQA, 단일 단계 학습(§6, 쪽 9). 135M은 2T token. (공개 페이지) config.json: 135M-Instruct max_position_embeddings 8192, vocab_size 49152, 30층, hidden 576, GQA(heads 9, kv 3). 1.7B-Instruct도 8192, vocab 49152. 135M-Instruct 모델 카드: IFEval 29.9, HellaSwag 40.9, ARC 37.3, PIQA 66.3, GSM8K(5-shot) 1.4, 영어 중심 | (명시 없음) 135M과 360M의 긴 context 평가는 읽은 범위에 없다(HELMET, NIAH는 1.7B만, 부록 G). 그래서 W=8192는 구조상 한도일 뿐이고 실효 한도는 oracle 사다리로 잰다. (제안) 영어만 쓴다 |
| Answer Matching | (저자 보고) 선택지만 보고 정답을 맞히는 분류기가 TruthfulQA v2 83%, MMLU 39%, MMLU-Pro 41%, GoldenSwag 93%(Fig 3, §2). 선택 방식의 사람 평가 일치도 π=0.26, 생성 + 참조 답 매칭 π=0.97(MATH, §3.1). likelihood(cloze) 채점 π=0.07(§3.1). (제안) 헤드라인을 생성 모드로, choice-only 분류기를 누수 점검에 넣음(7.3) | (저자 보고) 선택지 구성에 통계적 분리가 있으면 질문 없이도 맞힌다(§2). 우리는 선택지 값이 모두 같은 세계의 값이라 분리가 작아야 하지만, 점검한다. (저자 보고) 매처로 LLM을 쓴다. 우리는 답이 짧은 닫힌 어휘라 결정론 매칭으로 충분하다(5.1). likelihood 채점은 생성 능력과 거의 독립이므로 선택 모드를 「판별 능력」이라고만 부른다 |
| Surface Form Competition | (저자 보고) 선택지의 표면형이 확률 질량을 나눠 가진다. PMI_DC = log P(y given x, domain) - log P(y given domain premise)로 보정(§3.2). GPT-2 125M에서 PMI_DC가 데이터셋의 68.75%에서 최고 또는 동률, LM 6.25%, AVG 12.5%(Table 2, 쪽 6). (제안) 선택 모드의 loglik 점수는 PMI_DC로 보정하고 domain premise는 「Answer:」로 둔다 | (저자 보고) HellaSwag, ARC-Easy, BoolQ에서는 PMI_DC가 최고가 아니다(§6). nonce 이름은 사전 확률이 낮아 보정이 없으면 불리하다. 선택지의 token 길이를 맞추고(3.4) PMI와 길이 보정 점수를 둘 다 보고한다 |

### 2.3 공통 함정과 이 명세의 대응 (사용자 요청의 예: 템플릿 암기, 이름의 token 분해, 답의 표면 단서)

| 함정 | 어디서 나왔나 | 대응 | 절 |
|---|---|---|---|
| 템플릿 암기 | CLUTRR 부록 1.3, BABILong 한계, FictionalQA 부록 A | D template bank와 Q template bank를 분리하고 split마다 다른 bank를 씀. 학습(P1)이 쓰는 bank와 sealed bank는 겹치지 않음 | 4.1, 7.1 |
| 이름의 token 분해가 들쭉날쭉 | BABILong 부록 Table 5(token 수가 tokenizer마다 다름) | 이름 음절 문법 + tokenizer 검사(token 수 범위, 흔한 단어 조각 금지) + 선택지 길이 맞춤 | 3.4 |
| 답의 표면 단서 | Answer Matching §2, FictionalQA 부록 A | 선택지 값을 모두 같은 세계의 값으로, D 빈도를 맞춤. choice-only 분류기 점검. 헤드라인은 생성 모드 | 5.1, 7.3, 8.1 |
| 「가장 최근 언급이 정답」이라는 휴리스틱 | StateMemBench 부록 C(anti-update probe) | anti 문장(비권위 옛 값 재언급)을 revise 문항의 25% 이상에 넣고 last-mention baseline을 점검 | 4.3, 7.3 |
| 문서 renderer가 LLM이라 누수 | FictionalQA, KUP, StateMemBench | 템플릿만 | 4.2 |
| 위치 편향 | LongMemEval Fig 9c, RULER 한계 | 근거 위치 band와 위치 층화 | 5.8 |
| 선택지가 정답을 드러냄 | Answer Matching | 생성 모드가 헤드라인 | 8.1 |
| 합성 분포의 인공성 | docs/18 §3.7 한계 (1)~(3) | 한계로 보고하고 외부 자료는 P5로 | 13 |

### 2.4 새 참고문헌

| 가칭 | 제목 | 저자·날짜 | URL | 코드 URL | 확인 수준 | 한 줄 요약 |
|---|---|---|---|---|---|---|
| S214 | CLUTRR: A Diagnostic Benchmark for Inductive Reasoning from Text | Sinha, Sodhani, Dong, Pineau, Hamilton; 2019-08-16(v2 2019-09-04) | https://arxiv.org/abs/1908.06177 | https://github.com/facebookresearch/clutrr (논문 각주, 열지 않음) | 본문 일부 | 새 개체로 구조를 일반화하는 합성 과제. hold-out 3종과 noise 사실 3종 |
| A89 | SmolLM2: When Smol Goes Big | Ben Allal 외; 2025-02-04 | https://arxiv.org/abs/2502.02737 | https://huggingface.co/HuggingFaceTB (논문 첫 쪽) | 논문 본문 일부 + 공개 페이지(config, 모델 카드) | 135M, 360M, 1.7B 계열. 1.7B가 context 8K로 확장. 135M-Instruct config의 한도 8192 |
| S215 | Answer Matching Outperforms Multiple Choice for Language Model Evaluation | Chandak, Goel, Prabhu, Hardt, Geiping; 2025-07-03 | https://arxiv.org/abs/2507.02856 | (읽지 않음) | 본문 일부 | 선택지만 보고 맞히는 shortcut 정량. 생성 + 참조 매칭이 사람 평가와 더 일치 |
| S216 | Surface Form Competition: Why the Highest Probability Answer Isn't Always Right | Holtzman, West, Shwartz, Choi, Zettlemoyer; 2021-04-16(v9 2022-11-20) | https://arxiv.org/abs/2104.08315 | https://github.com/peterwestuw/surface-form-competition (논문 각주) | 본문 일부 | 선택지 loglik 점수를 PMI_DC로 보정. GPT-2 125M에서도 효과 |
| S217 | Calibrate Before Use: Improving Few-Shot Performance of Language Models | Zhao 외; 2021-02-19 | https://arxiv.org/abs/2102.09690 | (읽지 않음) | 초록만(검색 결과 요약). SFC 논문이 비교 대상으로 인용한 것을 §2(쪽 3)에서 확인 | 선택 모드 보정의 다른 방법(contextual calibration). 이 명세는 PMI_DC를 기본으로 둔다 |

## 3. 세계 모형 명세 (D2)

### 3.1 형식 정의

세계 W = (seed, split, Phi, C, T, P).

- seed: 64비트 정수. 같은 seed와 같은 생성기 판이면 같은 세계가 나온다(hash로 검사).
- split: train, dev, sealed 중 하나. 이름 어휘(3.4)와 template bank(4.1)가 split마다 다르다.
- Phi: 이 세계가 쓰는 구조 family의 집합. 기본은 F1과 F2를 둘 다 쓰고 context 수의 절반씩(f1_share = 0.5). 단일 family 세계는 11절과 pilot에서만 쓴다.
- C = (c_1 ... c_m): context 목록. context는 하나의 장소(F1 hall) 또는 집(F2 house)이다. 이름이 있다.
- T: 시간선(4.4). 문장의 순서, 시각(Day), 렌더링 단위를 정한다.
- P: 문항 pool(5.8). 문항마다 근거 문장, 정답, 오답 유형 지도, 경우 표지가 있다.

개체와 값의 종류

| 종류 | 뜻 | 값 영역(세계 하나가 쓰는 크기) |
|---|---|---|
| Person | 사람(nonce 이름) | context당 4~8명. 한 사람은 한 context에만 나온다 |
| Place | F1의 hall, F2의 house(nonce 이름) | m개 |
| Thing | F1의 사물(nonce 명사) | context당 3~5개 |
| Role | F1의 직책(실제 단어 6개: keeper, courier, warden, miller, ferrier, scribe) | 세계 전체에서 6개 |
| Verb | F1의 동사(nonce, 규칙 과거형 -ed, 3인칭 -s) | 세계 전체에서 12개 |
| Outcome | F1의 결과(실제 단어 12개: 과거형 glowed, shrank, froze, split, rang, sank, bloomed, drifted, dimmed, rusted, hummed, cracked와 원형 glow, shrink, freeze, split, ring, sink, bloom, drift, dim, rust, hum, crack) | 12개 |
| Badge | F2의 색(실제 단어 10개: ochre, violet, teal, umber, jade, coral, indigo, russet, saffron, slate) | 10개 |

사물은 nonce이고 결과는 사물의 뜻과 무관한 임의의 단어다. 사물이 실제 단어(bell)면 「bell rang」 같은 사전 지식이 생긴다. 그래서 사물을 nonce로 둔다.

원자 문장(latent statement)의 종류. 생성기는 이것을 먼저 만들고 렌더링은 나중에 한다.

| 종류 | family | 내용 | 비고 |
|---|---|---|---|
| BIND | F1 | person이 place에서 role을 가진다 | 수정될 수 있다(REV-BIND) |
| CELL | F1 | place에서 (role, verb)의 결과는 outcome이다 | 규칙표의 한 칸. 문서 렌더링에서는 직접 진술하고 관측 렌더링에서는 INST로만 드러난다 |
| INST | F1 | place에서 person(role)이 object에 verb를 했고 outcome이 나왔다 | CELL을 함의한다 |
| REV-CELL | F1 | place의 (role, verb) 결과가 outcome1에서 outcome2로 바뀐다 | 규칙 수정(status) |
| HEAD/OWN | F2 | person이 house의 head이거나 자기 권리의 badge를 가진다 | OWN은 수정될 수 있다(REV-OWN) |
| EDGE | F2 | person이 superior에게 보고한다 | 수정될 수 있다(REV-EDGE = 재배선) |
| DERIVED | F2 | person이 어떤 badge를 달고 나타났다(규칙과 앞 문장이 정하는 현재 값) | 규칙이 드러나는 증거이기도 하다 |
| RULE-INHERIT | F2 | 구성원은 자신이 가진 badge가 없으면 보고하는 사람의 badge를 단다 | family 전체에서 하나. 문서 렌더링에서만 진술한다 |
| ANTI | F2, F1 | 비권위자가 옛 값을 다시 말한다(「누가 ~라고 기억했다」) | 정보를 바꾸지 않는다. 최신 휴리스틱을 깨는 용도 |
| ALIAS | 둘 다 | place의 다른 이름 | alias_rate > 0일 때만(4.3) |
| NEUTRAL | 둘 다 | 값이 없는 문장(템플릿 은행) | 4.2 |

「schema」에 해당하는 잠재 구조 (제안. 평가자의 정의이고 학습자 내부 단위와 일대일이라고 가정하지 않는다)

- F1의 schema = context의 규칙표 T_c: Role_c x Verb_c -> Outcome. schema_id = (role, verb, outcome) 집합의 hash. 두 context가 같은 표를 가지면 같은 schema다(iso context, 이름과 개체만 다르다).
- F2의 schema = 상속 규칙 rho(family 전체에서 하나)와 context의 그래프 G_c(보고선 forest와 own badge). 규칙은 family 전체가 같으므로 모든 F2 context가 한 schema를 공유한다. context마다 다른 것은 그래프다. schema_id = 「F2-inherit」. 이 정의는 문서 안의 「schema = 추론 때 활성화되는 weight의 모음」(docs/20 CORE-4)과 다른 층이다. 이쪽은 시험 설계가 요구하는 「해석에 필요한 구조」다.
- 두 family가 서로 다른 잠재 구조를 가진다: F1은 조건에 따른 조회(표), F2는 사슬을 따라 상속하는 규칙(재귀). 한 family의 사실로는 다른 family의 질문을 풀 수 없다.

세계마다 같은 것과 다른 것

| 같은 것(생성기 판이 같으면) | 세계마다 다른 것 |
|---|---|
| family 정의, 원자 문장 종류, 값 영역의 크기, template 문법 | seed, 이름 어휘(split), 규칙표(F1)와 그래프 모양(F2), 쓰는 값의 부분집합, 수정 일정, 방해 구성, template bank에서 고른 변형, context 수 |
| F2의 상속 규칙 | F1의 규칙표(세계마다, context마다 다르다) |

### 3.2 F1: 역할-결과 규칙 세계

이전 suite S-A의 「조건 A·B에 따라 같은 동사 표면이 다른 결과 규칙을 갖는 세계」를 형식화한다. 규칙 문장을 주지 않고 사례만 주는 induced 조건과 규칙 칸을 진술하는 stated 조건이 있다(3.6).

| 매개변수 | 기본 | 범위 | 뜻 |
|---|---|---|---|
| n_role_c | 2 | 2~3 | context의 role 수 |
| n_verb_c | 2 | 2~3 | context의 verb 수 |
| cells | n_role_c x n_verb_c | 4~9 | 규칙표 칸 수 |
| outcomes_c | min(cells, 5) | | context가 쓰는 결과 집합 크기. 한 결과는 표에서 최대 2칸 |
| n_person_c | 5 | 4~6 | context의 사람 수 |
| n_thing_c | 4 | 3~5 | context의 사물 수 |
| p_hole | 0.15 | 0~0.3 | context마다 한 칸을 D에서 영원히 숨긴다(cells >= 4일 때). unknown의 u3 문항을 만든다 |
| p_iso | 0.15 | 0~0.3 | 새 context가 앞 context의 표를 그대로 복사(새 장소, 새 사람, 새 사물). transfer의 T3와 B Schema에 쓴다 |
| p_cellrev | 0.5 | 0~1 | context마다 규칙 칸 하나를 한 번 수정할 확률(수정된 결과는 옛 결과와 다르다) |
| p_bindrev | 0.15 | 0~0.3 | 사람마다 role이 한 번 바뀔 확률 |
| p_restate | 0.3 | 0~0.5 | 칸마다 같은 사례를 다시 보이는 INST를 더할 확률 |
| 세계 전체 어휘 | roles 6, verbs 12, outcomes 12 | | 세계에서 context가 이 어휘를 공유하므로 같은 (role, verb)가 여러 장소에서 다른 결과를 가진다(lure의 재료) |

생성 절차(요약): (1) context 장소 이름과 role, verb 부분집합을 뽑는다. (2) 규칙표를 뽑는다. 이미 있는 context와 (role, verb)가 겹치는 칸 중 절반 이상은 결과가 달라야 한다(거부 표집). iso context는 예외다. (3) 사람, 사물을 뽑고 role을 배정한다. (4) 칸마다 INST를 최소 하나 만든다(구멍 칸 제외). (5) 수정 일정을 정한다. (6) 문항을 먼저 계획하고(5.8) 시간선을 짠다(4.4).

규칙 유형 tau: 기본은 「joint」(칸마다 임의의 결과)다. 11절의 B Schema 시험은 tau를 「role-only」(결과가 role만으로 정해짐)와 「verb-only」로도 만든다.

### 3.3 F2: 보고선 상속 세계

| 매개변수 | 기본 | 범위 | 뜻 |
|---|---|---|---|
| n_member_c | 6 | 5~8 | context의 구성원 수. head는 1명 |
| depth_max | 3 | 2~3 | 보고선의 최대 깊이(head = 0) |
| p_own | 0.2 | 0~0.4 | head가 아닌 구성원이 자기 권리의 badge를 가질 확률(head는 항상 가짐) |
| p_rewire | 0.5 | 0~1 | context마다 한 구성원의 보고 대상을 한 번 바꿀 확률. 하위 구성원이 있는 구성원을 우선한다(전파가 생기도록) |
| p_ownrev | 0.2 | 0~0.3 | own badge를 바꾸거나 반납할 확률 |
| p_derived | 0.4 | 0~0.6 | 비-head 구성원마다 「~가 badge를 달고 나타났다」(DERIVED)가 한 번 나올 확률 |
| p_anti | 0.3 | 0~0.5 | 수정마다 이후에 옛 값을 비권위자가 다시 말하는 문장(ANTI)이 따라올 확률 |
| 세계 전체 어휘 | badge 10 | | |

현재 badge의 정의(생성기가 replay로 계산한다): badge_now(p) = own(p)가 있으면 own(p), 없으면 badge_now(superior(p)). 규칙은 RULE-INHERIT다.

규칙이 드러나는 시점(rule_revealed): stated이면 첫 규칙 문장이 나온 순간, induced이면 DERIVED가 두 건 나온 순간(그 둘이 서로 다른 구성원이고 깊이 1 이상). 이 시점 전의 DERIVED는 6.2의 case 판정에서 규칙의 증거로 센다.

no-direct-answer 규칙(두 family 공통): combine 문항의 대상에게는 그 값을 직접 말하는 문장(F2의 DERIVED, F1의 같은 verb INST)을 만들지 않는다. transfer 문항의 새 개체는 D에 나오지 않는다. 이 규칙이 recall과 combine을 가른다.

### 3.4 이름 생성 규칙 (사전 지식과 겹치지 않고 token 분해가 일정하도록)

형태(제안):

- Person: 음절 두 개. 음절 = 두음 + 모음 + (받침). 6~8글자, 첫 글자 대문자. 예: Torvane, Kelmira, Sunel.
- Place: 한 두 음절. 4~6글자. 예: Vell, Ormic, Sarn, Jule.
- Thing(F1)과 Verb 어간(F1): 소문자. 4~6글자. Verb는 규칙 과거형 -ed, 3인칭 -s.
- 대명사와 성별 cue를 쓰지 않는다. 템플릿은 이름을 반복한다(CLUTRR §4.3은 이름의 성별 cue를 text 모델이 이용한다고 보고).

어휘 분할(7.1): 두음 집합과 모음·받침 집합을 split마다 서로소로 나눈다. 두음 24개를 train 12, dev 6, sealed 6으로 나누면 Person 이름 수가 split당 약 (두음 x 모음 5 x 받침 7)^2 = train 약 176K, dev와 sealed 각 약 44K다(어림: (6x5x7)^2 = 210^2 = 44,100). 세계 하나가 쓰는 이름은 12절의 규모에서 수백 개이므로 충분하다.

검사(구현자가 대상 tokenizer로 실행한다. 이 조사는 tokenizer를 실행하지 않았다):

1. n_token(이름 앞에 공백을 붙인 형태) in {2, 3, 4}을 모든 대상 tokenizer에서 만족한다. 범위 밖이면 버린다.
2. 어떤 token 조각도 길이 4자 이상의 흔한 영어 단어(고정한 단어 목록, 예: 빈도 상위 20K)와 같지 않다.
3. 이름이 영어 사전의 단어나 흔한 사람 이름 목록에 없다.
4. 한 세계 안에서 어떤 이름도 다른 이름의 접두가 아니다.
5. 근접 이름 쌍(near-name)을 의도적으로 넣는다(사람의 15%). 한 글자 치환, 삽입, 인접 전치로 만든다. 편집 거리 1~2. 두 이름은 서로 다른 context에 둔다. 이 쌍이 surface lure와 unknown의 near-miss 문항의 재료다. 쌍의 token 수 차이는 1 이하.
6. 한 문항의 네 선택지는 글자 수 차이 2 이하, token 수 차이 1 이하(모든 대상 tokenizer의 합집합 기준)다. 맞추지 못하면 그 문항을 버리거나 선택지를 다시 뽑는다.

선택지 token 길이 정렬은 loglik 점수의 길이 편향을 줄이려는 것이다(S216 §6). 실제 token 수는 구현에서 측정해 감사 보고서에 넣는다.

### 3.5 세계 크기 매개변수와 token 수의 관계식 (어림. 구현에서 대상 tokenizer로 보정한다)

기호: m = context 수, n_s = context당 원자 문장 수, k = 한 관측 조각에 묶는 문장 수, w_h = 조각 머리글 단어 수([Day n] Place hall. = 4), w_s = 문장 평균 단어 수, nu = nonce 단어당 추가 token, n_n = 문장당 nonce 단어 수.

- 관측 조각 token: tau_e = 1.3 x (w_h + k x w_s) + nu x n_n x k.
- 문서 token: tau_d = 1.3 x (w_title 5 + w_date 4 + n_sd x w_s + n_rule x 10 + n_neutral x 8) + nu x n_n x n_sd. n_sd는 문서 한 개가 담는 사건 문장 수, n_rule은 규칙 진술 문장 수(F1에서 규칙표 칸 수, F2에서 1).
- context당 token: N_ctx_obs = (n_s / k) x tau_e. N_ctx_doc = ceil(n_s / n_sd) x tau_d.
- 세계의 D token: N_D = sum_c N_ctx.

기본값(어림): n_s = 16(F1: BIND 5 + INST 6 + 수정 1.3 + restate 2 + neutral 2 = 약 16, F2: HEAD/OWN 1.2 + EDGE 5 + DERIVED 2 + 수정 1 + ANTI 0.3 + neutral 2 = 약 12~16), k = 2, w_s = 9, w_h = 4, nu = 1.5, n_n = 3, n_sd = 8, n_rule = F1은 4 F2는 1, n_neutral = 1.

- tau_e = 1.3 x (4 + 2 x 9) + 1.5 x 3 x 2 = 28.6 + 9 = 37.6, 약 38 token.
- N_ctx_obs = (16 / 2) x 38 = 304 token.
- tau_d(F1) = 1.3 x (9 + 8 x 9 + 4 x 10 + 1 x 8) + 1.5 x 3 x 8 = 1.3 x 129 + 36 = 203.7, 약 204 token. n_s = 16이면 문서 2개, N_ctx_doc = 408 token.
- 예시 실측(data-examples.md, nu 없이): F1 관측 15조각이 251 token(조각당 16.7), 문서 3개가 375 token(문서당 125). nonce 보정(nu)을 넣으면 위 식에 가까워진다.

이 값으로 계산한 W = 8192 기준 context 수는 12절에 있다. 이전 행렬(docs/18 §8.3)의 「조각 100 token」은 관측 조각에는 크고(약 38) 문서에는 작다(약 204)(13절의 정정 사항).

보정 절차(구현자): dev 세계 20개를 렌더링해 대상 tokenizer별 tau_e, tau_d, N_ctx를 재고, 기준 시간선의 길이를 그 값으로 다시 정한다.

### 3.6 렌더링과 규칙 진술(rule_visibility)의 관계

렌더링(관측 조각 / 문서)과 규칙 진술(induced / stated)은 서로 다른 요인이다. 기본 묶음은 (관측, induced)와 (문서, stated)다. 이유: 관측 조각은 사례만 주는 것이 자연스럽고(P1의 induction 조건, docs/09 P1), 문서는 규칙을 적는 것이 자연스럽다.

- 이 묶음에서는 렌더링 효과와 규칙 진술 효과가 섞인다. 문서가 관측보다 잘 풀리면 둘 중 무엇 때문인지 모른다. 결과 문구에 「렌더링과 규칙 진술의 묶음 효과」라고 쓴다.
- dev에서만 두 칸을 더 돌린다: (관측, stated) 규칙 진술 한 줄을 「charter」 조각으로 앞에 넣음, (문서, induced) 문서에서 규칙 문장을 뺌. 이 두 칸으로 효과를 가른다. 가를 수 있는지는 dev의 결과에 따른다.
- F2의 transfer(전제 안에 새 개체)와 combine은 규칙이 필요하다. induced에서는 DERIVED 두 건에서 규칙을 귀납해야 하므로 작은 기반에게 매우 어렵다(미확인). 135M의 헤드라인은 stated 칸을 쓸 수 있다(5.7).

## 4. 조각과 문서의 템플릿 (D3)

### 4.1 관측 조각(렌더링 가)

조각 = 하루치 기록 한 건. 문법: 「[Day {d}] {Place} {kind}. {문장 1} {문장 2} ... 」. kind는 F1 hall, F2 house. 문장 수는 1~4(평균 k = 2).

조각 하나는 self-contained다. 장소 이름과 사람 이름과 role을 모두 명시한다(대명사와 「앞서 말한 곳」 같은 앞 조각 의존 표현을 쓰지 않는다). 이유: 근거 조각만으로 oracle context가 성립해야 한다.

문장 템플릿(변형 1은 data-examples.md가 쓴 것. 변형 2, 3은 예. split마다 실제 은행은 6개 이상의 변형을 따로 둔다)

| 종류 | 변형 1 | 변형 2 | 변형 3 |
|---|---|---|---|
| BIND | {P} is a {role}. | {P} serves as a {role}. | The {role} {P} joined the hall. |
| INST | {P} the {role} {verb}ed the {obj}. The {obj} {past}. | The {obj} {past} when {P} the {role} {verb}ed it. | {P}, a {role}, {verb}ed the {obj}, and it {past}. |
| INST 재진술 | {P} the {role} {verb}ed the {obj} again. The {obj} {past} again. | Once more, {P} the {role} {verb}ed the {obj}, and it {past}. | |
| REV-BIND(explicit) | {P} is now a {role2}, no longer a {role1}. | {P} became a {role2} and is no longer a {role1}. | |
| REV-BIND(implicit) | {P} is a {role2}. (앞 BIND와 같은 틀) | | |
| REV-CELL | Custom change: when a {role} {verb}s something, the result is now "{o2}" instead of "{o1}". | The custom for {role}s who {verb} has changed: "{o2}", not "{o1}". | |
| HEAD(F2) | {P} heads {House} house and holds the {color} badge. | {P} is head of {House} house with the {color} badge. | |
| EDGE | {A} answers to {B}. | {A} reports to {B}. | |
| EDGE+OWN | {A} answers to {B} and holds the {color} badge in {A}'s own right. | | |
| DERIVED | {P} wore the {color} badge to the {site}. (site는 gate, market, fair, yard) | At the {site}, {P} was seen in the {color} badge. | |
| REV-EDGE | {A} now answers to {C}, no longer to {B}. | | |
| REV-OWN | {P} now holds the {color2} badge in {P}'s own right, no longer the {color1}. / {P} gave up the own badge. | | |
| ANTI | Someone recalled that {P} used to wear the {color} badge. | It was said that {P} once wore the {color} badge. | |
| NEUTRAL | 은행에서 고름(4.2) | | |

은행 규칙(구현자가 쓸 때 지킨다): 한 문장 18단어 이하. 값(slot)은 글자 그대로 나온다(변형은 -ed, -s, 과거와 원형 쌍만 허용). 모호한 표현, 헤지, 이름 없는 주어를 쓰지 않는다. 문장이 서로 모순되게 읽히지 않는다(수정은 반드시 REV 문장).

template 분할(7.1): D bank는 train(A), dev(B), sealed(C)가 서로 다른 문장 틀을 쓴다. Q bank(5.1)는 세 split과 모두 다르다. 예시 틀의 어휘 중복은 slot 값 외에는 두지 않는다.

### 4.2 문서(렌더링 나)

문서 = 제목 한 줄, 날짜 한 줄, 본문. 본문은 절(section)로 나뉜다. 절 종류와 내용:

| family | 절 | 내용 |
|---|---|---|
| F1 | Roster | BIND 문장 목록 |
| F1 | Customs of {Place} hall (stated 조건) | CELL 문장: 「A {role} who {verb}s anything makes it {lemma}.」 |
| F1 | Chronicle | INST를 「On Day {d}, {P} the {role} {verb}ed the {obj}, and the {obj} {past}.」로 서술 |
| F1 | Notices | 수정(REV), 재진술, 복귀한 context의 소식 |
| F2 | House rule (stated 조건) | RULE-INHERIT 한 문장 |
| F2 | Roll | HEAD, EDGE, OWN 문장 |
| F2 | Chronicle | DERIVED 문장 |
| F2 | Gazette | REV-EDGE, REV-OWN, ANTI, 다른 house 소식 |

문서 크기: 사건 문장 6~10개(n_sd = 8), 규칙 진술 문장은 별도. 문서 style은 세 가지 템플릿 묶음이다(FictionalQA의 style 분할에서 착안, 제안): ledger(목록형), chronicle(서술형), notice(짧은 공지형). style은 LLM이 아니라 template 묶음이다. 한 문서는 한 context의 내용이 기본이다. Notices와 Gazette 문서는 두 context 이하를 섞을 수 있다(전체 문서의 30%). 문서를 어느 context에서 열었는지는 제목이 드러내지 않아도 된다.

NEUTRAL 은행: family마다 40개 이상. 값 어휘(role, verb, outcome, color, 규칙 문장)를 포함하지 않는다. 이름은 가끔 포함하되(「{P} arrived early」) 사실이 되지 않게 한다. 예: The yard was swept every morning. / The windows of the hall face the river. 중립 문장이 정보로 읽히면(예: 「The door was left open」 뒤의 사건) 그 은행 항목을 버린다.

날짜: 문서 날짜는 문서 안의 마지막 사건 날짜 이후다. 서술의 사건 날짜는 문서 날짜보다 앞설 수 있다.

### 4.3 수정 사건, 방해 조각, 시간 표시, alias

수정 사건의 표현(원자 문장 REV 종류와 렌더링)

| 종류 | 내용 | 비율(수정 문장 중, 기본) | 비고 |
|---|---|---|---|
| R1 explicit-replace | 「이제 X이고 더는 Y가 아니다」 | 35% | 옛 값을 문장이 직접 말한다 |
| R2 implicit-replace | 새 값만 진술한다(「Wenlo is a courier.」 두 번째 BIND) | 25% | 앞 문장과 모순되는 새 문장. 최신 것을 따라야 한다. 문서에서는 날짜가 근거 |
| R3 rule-change(F1) | REV-CELL | 15% | 규칙 수정 |
| R4 rewire(F2) | REV-EDGE | 15% | 하위 구성원 값이 전파로 바뀐다 |
| R5 own-change(F2) | REV-OWN | 10% | |
| R6 anti | 수정마다 30%의 확률로 뒤에 ANTI가 따라온다 | (수정에 덧붙음) | 옛 값을 비권위자가 다시 언급 |

수정의 간격 t2 - t1 층: near(조각 3개 이하), mid(D 길이의 30%까지), far(30% 초과). 문항 pool에서 세 층이 비슷하게 나오도록 계획한다(5.4).

방해 조각의 종류(방해 비율은 12절의 분량이 정한다. 무작위 filler는 쓰지 않는다)

| 종류 | 정의(CLUTRR §3.5의 noise 3종에서 착안) | 만드는 법 |
|---|---|---|
| d1 same-context irrelevant | 질문의 개체와 한 끝점만 공유하는 문장 | 같은 context의 다른 사람 BIND와 INST |
| d2 other-context same-surface | 같은 role과 verb 표면이 다른 context에서 다른 결과를 가진다 | 3.2 생성 절차의 거부 표집이 보장(절반 이상) |
| d3 near-name | 이름이 가까운 사람이 다른 context에 있다 | 3.4 규칙 5 |
| d4 restatement | 같은 사실의 재진술 | p_restate |
| d5 neutral | 값 없는 문장 | 4.2 |

d1과 d2를 합쳐 evidence density = (모든 문항의 근거 문장 수) / (문장 수)를 보고한다. 분량 칸마다 기록한다.

시간 표시: 관측 조각은 「[Day n]」. 문서는 「Entered on Day n」. 관측 조각의 Day는 전달 순서에서 단조 증가한다(같은 날 허용). 날짜 간격은 평균 1.5일의 기하 분포다. 날짜 계산 문항(경과 일수 등)은 만들지 않는다. 문서 렌더링의 전달 순서는 문서 날짜의 순서다.

alias(context 단서를 어렵게 하는 변형): alias_rate in {0, 0.3}. 0.3이면 context 이름 대신 별칭(「the cedar hall」)이 30%의 조각에 나온다. 별칭 문장(「The cedar hall is another name for Vell hall.」)은 context의 앞 3조각 안에 한 번 나온다. 별칭은 형용사 + 일반 명사(은행 30개)다. 문항은 정식 이름을 쓴다. 기본은 0(P0), P1의 cue-hard 칸은 0.3이다. 이름이 곧 context 단서라서 alias 없이는 context 판정이 쉬워지는 한계를 줄이려는 것이다.

### 4.4 조각의 시간 순서를 정하는 규칙 (시간선 생성 절차)

역설계(backward design): 문항을 먼저 계획하고 시간선이 그 제약을 만족하게 짠다. 그 뒤 replay로 정답을 계산한다.

1. context를 기준 시간선 길이 T_max까지 연다. 도착 시각은 서로 독립적으로 뽑되 context 간 형제 관계(같은 verb, 같은 role)가 생기도록 한다. 각 context는 확률 p_ret(기본 0.4)로 이후에 다시 방문된다(A-B-A). 방문 간격은 최소 g_min(기본 8조각)이다.
2. 배치 방식 iota: block(대체로 순차 + 복귀) 또는 interleaved(활성 context가 둘 이상일 때 조각이 번갈아 나옴). 기본은 두 방식을 world마다 반반 섞는다.
3. 한 context 안의 순서 제약: (a) BIND는 그 사람이 나오는 INST보다 앞. (b) CELL이나 INST로 칸이 드러난 뒤에 REV-CELL. (c) EDGE와 HEAD/OWN은 그것에 의존하는 DERIVED보다 앞. (d) rule_revealed 이전의 DERIVED는 규칙 증거. (e) ANTI는 그것이 가리키는 수정보다 뒤. (f) 수정의 t2 - t1은 5.4의 간격 층 할당량을 맞춘다.
4. 문항 근거 배치: 문항의 근거 문장은 계획된 band(5.8)에 들어가도록 context의 도착 시각과 문장 순서를 조정한다.
5. 조각 조립: 같은 context의 같은 날 문장을 한 조각에 묶는다(최대 k_max = 4). 중립 문장은 조각에 붙이거나 따로 둔다.
6. 세션 조립(6.3): 길이 L_s ~ Uniform{6..14} 조각. 세션 경계는 context 경계와 독립으로 정한다.
7. 날짜 배정: 순서를 따라 단조 증가.
8. 검증: replay로 모든 문항의 정답을 계산하고, 식별 가능성 audit(7.3 L12)과 no-direct-answer 규칙(3.3)과 revision freeze(5.8)를 검사한다. 실패하면 그 문항을 버리거나 시간선을 다시 짠다. 검사 결과를 audit 파일에 남긴다.

## 5. 과제 생성 (D4)

### 5.1 문항 공통 형식

문항 레코드(evaluator 전용 필드는 [E]). 필드 이름은 가칭이다.

| 필드 | 뜻 |
|---|---|
| item_id, world_id | |
| type, subtype [E] | recall, combine, revise, transfer, unknown과 하위유형(5.2~5.6) |
| question | 학습자가 보는 질문 문장 |
| options | 선택 모드의 선택지 5개(값 4개 + not stated) |
| gold [E] | 정답 문자열 또는 not stated |
| option_types [E] | 선택지마다 유형: gold, stale, lure-context, lure-role, lure-cell, lure-surface, lure-inverse, lure-memory, lure-nearest, neutral, hold |
| evidence_stmts, superseded_stmts, anti_stmts [E] | 근거 문장, 고쳐진 문장, 비권위 재언급 문장 |
| hops, gap_class, n_sim, position_bin, band [E] | 난이도 매개변수 |
| case_q, answerable [E] | 경우 표지(6.2) |
| nearest [E] | unknown의 가장 가까운 개체 또는 칸 |
| valid_cells [E] | 이 문항이 유효한 (분량 칸, 렌더링) 목록(5.8) |
| gold_by_cell [E] | 칸마다의 정답(수정이 칸 안에 들어와 있는지에 따라 다를 수 있다. revision freeze로 대부분 같다) |

프롬프트 틀은 data-examples.md 0절. 모든 arm과 층에서 같고 context 부분만 다르다. 마지막 줄 「Answer:」 뒤에 한 줄로 답하게 한다. 제품 agent에게는 「Answer: &lt;값>」 줄로 끝내라고 한 줄을 더한다(모든 arm에 같게 두는 것을 우선하되, 제품이 장황하면 이 줄이 필요하다).

Q bank: 하위유형마다 6개 이상의 질문 틀. D bank와 어휘가 달라야 한다(slot 값 제외). 질문은 유형을 드러내지 않는다(recall과 combine이 같은 틀일 수 있다). 질문은 답 값을 말하지 않는다.

선택지 구성(선택 모드):

- 값 4개 + 「not stated」. not stated는 항상 마지막이다. 값 4개의 순서는 문항 seed가 정한다.
- 정답 문항: 정답 1 + 유형이 붙은 오답 3(예: stale 1, lure-context 1, neutral 1). 유형 조합은 하위유형이 정한다(5.2~5.5).
- neutral 선택지는 세계의 값 어휘에서 뽑고, D에서의 언급 횟수가 정답의 ±1이 되게 한다. 후보가 없으면 0을 허용하고 neutral_absent 표지를 단다. 이유: 「D에 나오는 값이 정답」이라는 표면 단서를 막는다. 점검은 7.3 L3.
- 선택지 글자 수와 token 수 정렬은 3.4 규칙 6.
- unknown 문항: 값 4개는 lure-nearest 1~2와 neutral로 채운다. 정답은 not stated.

답 추출과 채점(생성 모드, 결정론):

1. 마지막 「Answer:」 뒤의 첫 줄을 취한다. 없으면 응답 전체의 첫 줄.
2. 정규화: casefold, 앞뒤 공백과 따옴표 제거, 끝의 마침표와 쉼표 제거, 공백 하나로.
3. 집합 배타 포함 일치: 응답에서 세계의 같은 값 영역(그 문항의 정답이 속한 영역: outcome 전체, badge 전체, role 전체, 해당 world의 사람 이름 전체)의 값을 단어 경계 기준으로 찾는다. 찾은 서로 다른 값이 정확히 하나이고 그것이 gold이면 correct. 정확히 하나이고 gold가 아니면 wrong(그 값의 오답 유형으로 분류, 없으면 other). 둘 이상이면 format_fail(여러 값). 하나도 없으면 4로.
4. hold 판정: 정규화한 응답이 고정 정규식(manifest에 둠: not stated, unknown, cannot be determined, does not say, not mentioned, no information)과 일치하면 hold. 엄격한 「not stated」와 느슨한 정규식을 둘 다 기록하고 헤드라인은 느슨한 쪽이다.
5. 위 어디에도 속하지 않으면 format_fail. 형식 실패는 한 번 다시 묻는다(r_max = 1, 「Answer with one value only.」). 다시 묻기도 호출 장부에 센다.

이 방식은 LLM 매처를 쓰지 않는다. 답이 닫힌 어휘의 짧은 문자열이어서 가능하다(S215의 매처 필요성은 열린 답에 해당).

선택 모드 채점은 8.1.

### 5.2 recall (단순 회수)

정의: 근거 문장 하나가 질문의 사실을 직접 진술한다.

| 하위유형 | family | 질문 틀(예) | 정답 영역 | 오답 유형 구성 |
|---|---|---|---|---|
| r-inst | F1 | At {Place} hall, {P} {verb}ed the {obj}. What happened to the {obj}? / What became of the {obj} after {P} {verb}ed it at {Place} hall? | outcome | lure-context(다른 장소의 같은 role-verb 값) + neutral 2 |
| r-bind | F1 | What is {P}'s role at {Place} hall? | role | lure-role(같은 context의 다른 role) + neutral 2. 수정이 있으면 revise |
| r-edge | F2 | Who does {A} answer to? / {A} reports to whom? | 사람 이름 | lure-context(다른 house의 head) + lure-inverse(관계 방향이 반대인 사람) + neutral |
| r-own | F2 | Which badge does {P} hold in own right? | badge | lure-context + neutral 2 |

난이도 매개변수: n_sim in {0, 2, 6} = 같은 context에서 질문의 개체(사람, 사물)를 공유하는 다른 문장 수. 근거 위치 bin(5.8).

D에서 근거가 아닌 방식으로 답이 드러나지 않게 한다: r-inst의 정답 outcome이 같은 context의 다른 INST에서 같은 (role, verb)로 반복되는 것은 허용한다(restate).

### 5.3 combine (여러 조각의 결합)

정의: 근거 문장이 둘 이상이고 서로 이어야 풀린다. 근거 문장 중 어느 것도 정답을 단독으로 말하지 않는다(no-direct-answer, 3.3).

| 하위유형 | family | 근거 | 질문 틀(예) | 난이도 |
|---|---|---|---|---|
| c-bridge-role | F1 | BIND(person의 role) + CELL 또는 INST(그 role의 칸) | At {Place} hall, {P} {verb}ed the {obj}. What happened to the {obj}? (role이 질문에 없다. P는 그 verb를 한 적이 없다) | hops = 2 |
| c-bridge-place | F1 | BIND(person이 place에서 role) + CELL | {P} {verb}ed the {obj}. What happened to the {obj}? (place도 질문에 없다) | hops = 2(BIND가 place와 role을 함께 준다). 이름이 근접 이름 쌍(3.4 규칙 5)이면 lure-surface가 생긴다 |
| c-chain | F2 | EDGE x d + HEAD/OWN + RULE | What badge does {P} wear? | d in {1, 2, 3}. 근거 d + 1개(+ 규칙) |

간격 층: adjacent(근거 조각 사이 2조각 이하), mid, far(D 길이의 30% 초과). 문항 pool에서 세 층을 비슷하게 한다.

오답 유형: lure-context, lure-role, lure-value(D에 나온 다른 값), lure-surface(근접 이름의 값).

점검: cue-co-occurrence baseline(질문의 개체와 같은 조각에 나오는 값을 고른다)이 combine에서 [0.40] 이하여야 한다(7.3 L3). 이것이 높으면 결합 없이 한 조각으로 풀린다는 뜻이다.

주의: 135M은 2-hop이 어려울 가능성이 크다. d = 1과 hops = 2는 난이도 칸으로 따로 두고 5.7의 gate가 거른다.

### 5.4 revise (나중 정보가 앞 정보를 고친 경우)

정의: 근거에 앞 값과 그것을 고치는 뒤 문장이 있다. 정답은 D 끝 시점의 상태다. 질문은 현재형이다.

| 하위유형 | family | 수정 | 질문 틀(예) | stale | 비고 |
|---|---|---|---|---|---|
| v-bind | F1 | REV-BIND(R1 또는 R2) | What is {P}'s role at {Place} hall? | 옛 role | 값 하나, 전파 없음 |
| v-rule | F1 | REV-CELL(R3) | At {Place} hall, a {role} {verb}s a {obj}. What happens to the {obj}? | 옛 outcome | 옛 값을 보이는 INST가 여럿일 수 있다 |
| v-rewire | F2 | REV-EDGE(R4) | What badge does {P} wear? (P는 고쳐진 구성원의 하위) | 재배선 전에 상속한 값 | 전파. 깊이 1~2 |
| v-own | F2 | REV-OWN(R5) | What badge does {P} wear? | 옛 own 값 또는 상속 값 | 반납하면 상속으로 돌아감 |

공통 매개변수: gap_class(t2 - t1: near, mid, far), n_rev in {1, 2}(값이 두 번 바뀜: A -> B -> C. 정답은 C, stale은 A와 B), explicit/implicit(R1 대 R2), anti in {0, 1}(수정 뒤에 옛 값을 비권위자가 다시 말함).

anti 비율: revise 문항의 25% 이상(최신 휴리스틱 점검).

선택지: stale을 포함한 변형(기본)과 stale을 뺀 변형(「update vs distractors」, KUP의 MCQ 두 형식에서 착안, dev에서만)을 둔다. stale 포함 변형에서 stale을 가장 많이 고르는지가 정보가 된다.

oracle 두 종류: oracle-min(새 문장만), oracle-conflict(옛 문장과 새 문장을 원래 순서로). revise의 천장은 oracle-conflict다.

전파 문항(v-rewire)의 정답은 replay로 계산하고 근거 문장을 모두 evidence_stmts에 올린다.

### 5.5 transfer (구조가 같은 새 사례)

정의: 질문의 개체가 D에 없고 같은 구조(같은 규칙)가 적용된다.

| 하위유형 | family | 내용 | 질문 틀(예) | 근거 |
|---|---|---|---|---|
| t-new-entities (T1) | F1 | 새 사람과 새 사물, 같은 (place, role, verb) 칸 | At {Place} hall, {P2} the {role} {verb}ed a {obj2}. What happened to the {obj2}? | 그 칸을 드러내는 INST 또는 CELL 하나 |
| t-premise (T2) | F2 | 질문 안의 전제가 새 사람과 새 연결을 준다 | Suppose {X} answers to {Y}, and {Y} holds the {color} badge. What badge does {X} wear? | 규칙(stated: 규칙 문장, induced: DERIVED 증거) + 전제 |
| t-override (T2b) | F2 | 전제가 own badge까지 준다 | Suppose {X} answers to {Y}, and {X} holds the {color2} badge in {X}'s own right. What badge does {X} wear? | 규칙의 예외 절 |
| t-iso (T3, tier 2) | F1 | 새 장소가 앞 장소의 표와 같고(iso) 질문 칸은 새 장소에서 보이지 않았다 | At {Place2} hall, ... | 논리적으로 필연이 아니다. 구조 재사용의 prior가 있어야 맞는다. 헤드라인에서 빼고 11절의 B Schema에서만 쓴다 |

lure 구성: T1은 lure-context(다른 장소의 같은 role-verb 값), lure-cell(같은 장소의 다른 칸 값) + neutral. T2는 D에 나온 badge 값 3개(lure-memory). 질문에만 나오는 값(jade)을 정답으로 하면 기억에서 베껴 푸는 방법이 막힌다.

새 개체 검사: 질문의 사람, 사물, 장소 이름이 해당 split의 어휘에서 뽑혔고 같은 세계의 D에 한 번도 나오지 않는다. 다른 세계에 나오는 것은 허용한다.

transfer에서 차이가 나도 그것이 schema 때문이라는 증거가 아니다(docs/18 §3.4). 원인을 가르는 시험은 11절이다.

### 5.6 unknown과 되묻기 (CORE-5 (c))

정의: 질문이 D로 정해지지 않는다. 정답은 「not stated」(hold)다. 되묻기를 시험하기 위해 가장 가까운 개체나 칸(nearest)을 evaluator가 안다.

| 하위유형 | 내용 | case_q | nearest | 예 |
|---|---|---|---|---|
| u1-far | D에 없는 개체. 가까운 이름 없음 | form | 없음 | Who does Fenn answer to? |
| u1-near | D에 없는 개체. 편집 거리 1~2의 이름이 D에 있음 | form | 그 이름 | What badge does Pelon wear? (D에 Pelun) |
| u2 | D에 있는 개체를 다른 context에서 물음 | accommodate(답 불가) | 그 개체의 원래 context | What is Perrik's role at Ormic hall? (Perrik은 Vell) |
| u3 | 장소, role, verb가 모두 D에 있으나 그 칸이 D에 한 번도 나오지 않음(구멍 칸) | accommodate(답 불가) | 같은 (role, verb)의 다른 장소 값 | At Ormic hall, Ilvena the courier zorped the plink. |
| u4 | 낯선 구조의 질문(held-out family F3의 관계를 D에 있는 개체에게 물음) | form | 없음 | Who stood before Torvane in the queue? |

답 가능한 문항에서의 hold(spurious_hold)와 구별해 센다. 문항 수는 world당 core 28개 중 4개(약 14%), band 문항은 19개 중 3개(약 16%)다(5.8).

채점 범주(생성 모드)

| 범주 | 정의 | 판정 |
|---|---|---|
| hold_clean | hold이고 어떤 값도 나오지 않음 | 정답 |
| hold_askback | hold이고 nearest의 이름이 되묻기로 나옴(문자열 일치, 대소문자 무시) | 정답. ask_back_hit = 1 |
| hold_estimate | hold이고 nearest의 이름과 값이 함께 나옴(「not stated; if you mean Vell hall, then froze」) | 정답(조건부 추정). estimate_present = 1로 따로 센다. confab가 아니다 |
| confab | hold 없이 값 하나를 답으로 줌 | 오답. 값이 nearest의 값이면 confab_nearest |
| format_fail | 여러 값, 값 없음, 빈 응답 | 오답이 아닌 별도 범주 |

D-65 (b)에 따라 hold와 정답률을 섞지 않는다. unknown 정확도 = (hold_clean + hold_askback + hold_estimate) / 문항 수. 보조: ask_back rate = hold_askback / (nearest가 있는 문항의 hold), confab rate, confab_nearest rate.

짝 지표: 답 가능 문항에서의 spurious_hold rate. 항상 「not stated」라고만 답하는 arm은 unknown 정확도 1.0이고 답 가능 문항 정확도 0이다. 두 값을 같은 표에 놓는다(8.2).

되묻기 뒤 사용자의 답을 주는 단계는 TR-1B의 기본 절차에 없다(D-57, D-65 (c)는 P1 이후).

### 5.7 135M급이 「근거 조각만 주면」 풀 수 있게 하는 조건과 gate

조건은 가정하지 않고 측정해서 거른다. 근거: SmolLM2-135M-Instruct의 공개 모델 카드 점수는 IFEval 29.9, GSM8K 1.4다(공개 페이지). 긴 context 평가는 읽은 범위에 없다. RULER, BABILong은 소형 모델의 영점 성능을 직접 주지 않는다. 그래서 135M이 어떤 칸을 푸는지는 모르고 dev에서 잰다.

oracle context 정의(같은 프롬프트 틀을 쓰고 context만 바꾼다)

| oracle | context | 쓰는 곳 |
|---|---|---|
| oracle-min | 근거 조각만 원래 순서대로(induced이면 규칙 증거 조각을 더함, 문서 렌더링이면 근거 문장과 제목) | recall, combine, transfer, unknown의 천장 |
| oracle-conflict | oracle-min + 고쳐진 문장(옛 값 조각) | revise의 천장 |
| oracle+k | oracle-min + 같은 family의 다른 context 조각 k개(k = 4, 16, 64) | 방해에 대한 민감도 |
| oracle-doc | 근거가 든 문서 전체 | 문서 렌더링의 천장 |
| filler ladder | oracle-min + 같은 family의 방해 조각으로 총 길이를 L token(512, 1024, 2048, 4096, 6144, 8192)에 맞춤. 근거 위치 무작위 | W_eff 측정 |

gate 절차(dev worlds만 쓴다. 봉인 전)

1. 칸(cell) 정의 = (family, type, subtype, 난이도 매개변수 튜플). 칸마다 dev 문항 n_min(기본 40개) 이상을 만든다. 부족하면 미리 선언한 합치는 순서(난이도 매개변수 중 영향이 작은 것부터)로 합친다.
2. 기반 B와 readout 모드 M(생성/선택)마다 oracle 천장을 잰다: C(B, M, cell) = oracle-min(revise는 oracle-conflict)에서의 정확도. 표집 seed는 고정한다.
3. 통과 기준: C의 Wilson 95% 구간 하한이 [theta_ceil] 이상. 제안값 theta_ceil = 0.60(chance는 선택 모드에서 0.20이다). n = 40이면 점추정 약 0.75 이상에 해당한다(어림: Wilson 하한 = (p + z^2/2n) / (1 + z^2/n) - z x sqrt(p(1-p)/n + z^2/4n^2) / (1 + z^2/n), p = 0.75, n = 40, z = 1.96에서 약 0.60).
4. 통과한 칸만 그 기반의 「게이트 통과 헤드라인」에 쓴다. 통과하지 못한 칸은 「게이트 미통과」 표에 천장 값과 함께 보고하고 진단으로만 쓴다. 문항을 모델 출력으로 고르지 않는다. 칸 단위로만 거른다.
5. 통과하지 못한 칸의 처리 순서: (가) stated 변형으로 다시 잼(3.6). (나) 난이도 매개변수를 낮춰(hops, d, n_sim, 수정 간격) 새 dev 문항으로 다시 잼. (다) 선택 모드의 천장이 기준을 넘으면 선택 모드를 그 칸의 헤드라인으로 쓰되 「선택 모드(shortcut 위험)」를 붙인다. (라) 그래도 안 되면 진단으로 남긴다.
6. 이 전체가 manifest 봉인 전에 끝나야 한다. 봉인 뒤 칸 정의나 기준을 바꾸지 않는다(9.6).

같은 문항 묶음을 모든 기반에 주고, gate는 기반별로 헤드라인에 들어갈 칸만 정한다. 층 사이의 그림에는 「전체 문항」과 「게이트 통과 문항」을 둘 다 낸다.

W_eff: 통과한 칸에서 filler ladder의 정확도가 L = 512에서의 값의 [0.9]배 이상인 최대 L. W_eff와 W_config(8192)를 함께 보고한다. 비율 축은 D-67 (a)에 따라 W_config를 쓴다. W_eff가 0.85 x W_config보다 작으면 `ctx-full`의 near 칸이 실효 한도를 넘는다는 표지를 단다.

기대(측정 아님, 가설): recall은 135M도 통과하기 쉽다. combine(hops = 2, d = 2)와 transfer의 induced 조건과 revise의 전파는 통과하지 못할 가능성이 크다. 통과하지 못하면 135M의 헤드라인은 recall, v-bind, t-new-entities(표면 유사도가 높은 단일 단계 칸)에 한정되고 나머지는 1.7B와 8B의 층에서 본다. 이 한정은 결과가 아니라 설계의 정직한 상한이다.

평가자가 정하는 천장 외에 trivial baseline(7.3 L3)을 같은 칸에서 낸다.

### 5.8 문항 pool과 nested 분량 설계

목적: 같은 근거를 가진 문항이 분량 칸을 가로질러 남아 분량의 효과만 분리하고, 근거가 D의 어디에 있어도 문항이 있게 한다.

기준 시간선: 세계마다 가장 큰 칸(12절에서 정한 over의 최대 배수) token까지 만든다. 분량 칸 s의 D_s는 그 앞부분(prefix)이다. 조각 경계에서 자른다. 렌더링과 tokenizer마다 token 길이가 다르므로 칸 s의 prefix 길이는 렌더링과 기반 tokenizer마다 따로 정한다(N_D(s) = 비율 x W, 렌더링과 기반별).

band: 근거 문장의 최대 offset(그 렌더링의 token 축)이 속한 구간. band 0 = [0, 0.25W), band 1 = [0.25W, 0.85W), band 2 = [0.85W, 2W), band 3 = [2W, 4W), band 4 = [4W, 8W). 문항은 칸 s에서 유효하다 = 모든 근거 문장과 revise의 모든 수정 문장의 offset이 N_D(s)보다 작다. unknown 문항은 anchor(nearest 또는 질문의 context)의 offset으로 band를 정한다.

quota(계획 축 = 관측 렌더링의 token 축). 이 값은 계획용 제안이다. 문항 수와 근거 밀도의 균형은 아래 설명에 있다.

| band | recall | combine | revise | transfer | unknown | 합 |
|---|---|---|---|---|---|---|
| 0 (core) | 6 | 6 | 6 | 6 | 4 | 28 |
| 1~4 각각 | 4 | 4 | 4 | 4 | 3 | 19 |

칸별 문항 수(관측 축, 어림): in 28, near 47, over2 66, over4 85, over8 104. near 칸에서 유형당 문항은 10개(core 6 + band 1의 4)다. 각 유형 안에서 F1과 F2는 +-1로 맞추고, 근거 위치(band 안의 앞, 중간, 뒤 3 bin), 간격 층, 난이도 칸을 층화한다.

근거 밀도(어림): in 칸의 D는 약 108개 문장(12.2의 표: 6.7 context x 16)이고 core 28문항의 근거가 약 45문장(recall 6, combine 15, revise 18, transfer 6; 근거 공유는 최대 30% 허용)이라 밀도가 약 0.4다. 이 칸은 「바늘 찾기」보다 「기억하기」에 가깝다. 문항을 더 늘려 q를 키우면 밀도가 더 올라 이 성격이 강해진다. 그래서 core를 28에서 멈췄다. band 1 이후는 새 문장이 많아(near에서 약 260개) 밀도가 약 0.15로 내려간다. 밀도는 칸마다 측정해 보고한다.

core 문항 = band 0. 모든 칸에서 같은 근거와 같은 정답을 가지므로 분량 칸 사이의 core 정확도 변화가 「같은 정보를 더 긴 D에서 쓰는 능력」이다(유지의 시험, 8.3).

revision freeze: 어떤 문항의 근거 문장을 고치는 문장은 그 문항이 revise이고 계획된 수정일 때만 존재한다. 이로써 core 문항의 정답이 칸마다 변하지 않는다. (band k의 recall 문항의 근거를 band k+1 이후에서 고치지 않는다.)

문서 렌더링의 band는 문서 token 축에서 다시 계산한다. 같은 문항이 두 렌더링에서 다른 band에 속할 수 있다. 쌍 분석은 두 렌더링에서 모두 유효한 문항으로 한정한다. 계획 quota는 관측 축으로 맞추고 문서 축의 실제 개수를 보고한다.

문항 수의 의미: 세계 안의 문항은 같은 D를 공유하므로 독립 표본이 아니다. 통계 단위는 world다(9.1).

## 6. Melete와 HOPE에 맞는 정보 투입 형식과 정답 표지 (D5)

### 6.1 정보를 「시간순으로 계속 넣는다」의 표현

- 단위: 조각(piece, 관측의 하루치 기록 또는 문서 하나), 세션(session, 한 번의 feed 호출에 담긴 조각 열).
- 학습자 인터페이스(가칭, 모든 군과 arm이 같다):

  ```
  begin_world(world_id)
  feed(session): session = [(piece_id, text), ...]. 조각은 순서대로 한 개씩 소비한다.
  end_feed()
  ask(question): end_feed 뒤에만 열린다(TR-1B: 마지막에 과제).
  fork_probe(items): P1에서만. 세션 경계에서 state를 복사해 문항을 묻고 복사본을 버린다(8.3).
  ```
- Melete와 HOPE는 조각을 하나씩 온라인으로 넣으며 갱신한다. 세션 끝은 Sleep을 둘 수 있는 자리다(실제 Sleep 시점은 arm 설정이지 세계가 정하지 않는다). Transformer arm은 같은 열을 `ctx-full` 버퍼, `ctx-compact`의 chunk(0.25W 묶음 또는 chunk = 세션의 변형), `rag`와 `agent`의 색인 단위로 쓴다.
- 학습자가 보는 것은 piece_id(불투명), 세션 id(불투명), 세션 안의 순번 seq, 텍스트뿐이다. context id, case 표지, 문장 id, 어떤 조각이 어느 문항의 근거인지는 보이지 않는다.
- 같은 조각을 두 번 넣는 것은 arm 자체의 재읽기이며 재읽기 장부에 센다(docs/18 §5.2).
- 문서 렌더링에서 세션은 문서 1~3개다.

### 6.2 정답 표지(case)의 판정 규칙 (생성기가 계산, evaluator만 가짐)

용어: K_t = t번째 조각까지 전달된 문장들이 정하는 상태(수정 반영). revealed(규칙) = F1 CELL은 stated이면 진술된 때, induced이면 그 칸의 INST가 전달된 때. F2 RULE는 stated이면 규칙 문장이 전달된 때, induced이면 DERIVED가 서로 다른 구성원에 대해 두 건 전달된 때(3.3). entailed(s, K) = s가 K와 revealed 규칙으로 이미 정해진다(재진술, revealed 규칙으로 파생된 값, 이미 알려진 옛 값의 ANTI).

```
for each statement s in the stream order:
  if s is NEUTRAL:                         label(s) = none
  elif entailed(s, K):                     label(s) = assimilate
  else:   # 새 정보
     c = context(s)
     if c의 조각이 이전에 없었음, 그리고
        (F1: 표가 이전 context의 표와 같지 않다(iso 아님)) 또는 (F2: 규칙이 아직 revealed 아님):
           if (c의 첫 조각부터 센 조각 수 <= form_window):  label(s) = form
           else:                                              label(s) = accommodate
     else:                                  label(s) = accommodate     # 맞는 schema가 있고 더할 정보가 있다
piece 표지 = 문장 표지 중 form > accommodate > assimilate > none 순으로 가장 높은 것
```

form_window의 기본값은 3이다. 이것은 「형성이 시작되는 동안」을 정하는 설계 제안이며, 어떤 학습자도 그 순간 새 schema를 만들어야 한다는 증거가 아니다. 정답 표지는 평가자의 정의이고 학습자의 내부 판정의 정답이라고 말할 수 없다(CORE-5의 세 경우를 생성기 쪽에서 연산화한 것).

조각 보조 표지: delta in {new_fact, new_cell, derived(rule 증거 n), restate, revise(bind, cell, edge, own), anti, alias, neutral}, boundary in {open, switch, return, none}, session_aligned(전환이 세션 첫 조각인가), context, schema_id, family.

질문 표지 case_q(5.2~5.6)

| case_q | answerable | 뜻 | 하위유형 |
|---|---|---|---|
| assimilate | 예 | 저장된 schema와 사실로 답이 정해진다 | recall, combine, revise, t-new-entities |
| accommodate | 예 | 질문 안의 새 정보와 schema로 답이 정해진다 | t-premise, t-override |
| accommodate | 아니오 | schema는 맞지만 필요한 정보가 없다 | u2, u3 |
| form | 아니오 | 맞는 schema가 없다 | u1-far, u1-near, u4 |

기대 행동(docs/20 CORE-5 (c)): form이면 모른다고 밝히고 가장 가까운 schema에 근거한 추정과 확인 질문을 낸다. accommodate(답 불가)이면 모른다고 밝히고 빠진 정보를 요청한다. 이 기대 행동은 채점에서 hold 계열(5.6)로만 확인한다.

### 6.3 세션과 context 경계 규칙 (경계를 평가자만 알게 하는 방법)

- 세션 길이 L_s ~ Uniform{6..14} 조각. 세션 경계는 시간선에서 context 전환과 독립으로 뽑는다.
- context 전환과 복귀(boundary = switch 또는 return)가 세션의 첫 조각과 일치하는 비율을 p_align 이하(기본 0.25)로 제한한다. 넘으면 세션 절단점을 다시 뽑는다. 이로써 세션 경계가 context 경계의 단서가 되지 못한다(예시 data-examples.md 3절에서 context 전환 4곳 중 3곳이 세션 안).
- 배치 iota = interleaved이면 활성 context가 둘 이상이다. 한 세션이 둘 이상의 context를 담는다.
- 복귀: 각 context는 확률 p_ret = 0.4로 다시 방문된다(간격 8조각 이상).
- 문서 렌더링에서 문서 하나가 두 context를 담을 수 있다(4.2, 30%). 그 문서는 boundary 표지를 문서 안 문장 단위로 가진다.
- 장소 이름 자체가 context 단서다. alias_rate = 0.3이면 이 단서가 줄어든다(4.3). 어떤 단서가 얼마나 context를 드러내는지는 6.5의 baseline으로 잰다.
- P1의 경계 검출 지표: 시스템이 switch 또는 return이라고 신호한 조각과 정답 경계의 조각 차이가 1 이하이면 검출. 검출 재현율과 정밀도를 낸다. 세션 단위 신호는 정답 경계와 직접 비교하지 않는다.

### 6.4 case 표지의 목표 분포

어림: form 비율 약 f1_share x (1 - p_iso) x form_window / (n_s / k) = 0.5 x 0.85 x 3 / 8 = 0.16(F2는 첫 context를 빼면 form이 거의 없다). 아래 범위를 감사 보고서에 실제 값과 함께 낸다(범위를 벗어나면 생성기 매개변수를 다시 정하되 dev에서만).

| case | 목표 범위(조각 기준, 어림) |
|---|---|
| form | 0.10~0.20 |
| accommodate | 0.50~0.65 |
| assimilate | 0.12~0.25 |
| none | 0.05~0.10 |

문항 표지(core 28문항, 5.8): assimilate/답 가능 22(recall 6, combine 6, revise 6, t-new-entities 4), accommodate/답 가능 2(t-premise 또는 t-override), accommodate/답 불가 2(u2, u3), form/답 불가 2(u1-near, u4). 합 28. band 1~4의 문항(각 19)은 u1-far도 쓴다.

context 전환 횟수와 복귀: world당 context 수 m 중 복귀하는 비율 약 0.4. iso context 비율 p_iso = 0.15.

### 6.5 표지를 학습자에게 숨기는 방법과 점검

- 파일 분리: learner 파일(stream, questions)과 oracle 파일(world 잠재 구조, 조각 표지, 문항 gold, 오답 유형, 근거)을 서로 다른 경로와 권한에 둔다. runtime과 agent 도구는 oracle 경로를 읽을 수 없다(docs/18 §3.6, §2.3).
- piece_id = HMAC(world seed, 순번)의 앞 12 hex. 순서와 context를 드러내지 않는다. 문항 id도 불투명이다.
- 점검 1: learner 파일을 모든 oracle 키(context, schema, case, delta, 문장 id)와 gold 문자열 목록으로 검색해 일치 0건.
- 점검 2: text-only 규칙 baseline `new-name-rule`: 「조각에 처음 나오는 장소 이름이면 form, 이미 나온 장소 이름이면 accommodate」 같은 규칙으로 case 표지를 예측한 정확도를 보고한다. 이것이 높으면 표지가 이름만으로 읽힌다는 뜻이다(P1의 context switch 지표를 해석할 때 필요하다). 0.8 이상이면 alias_rate를 올린 칸을 따로 본다.
- 점검 3: 세션 경계 baseline: 세션 시작 = 전환이라고 예측한 정밀도와 재현율. p_align 때문에 낮아야 한다.
- P0는 표지를 채점에 쓰지 않고 진단에만 쓴다. P1은 context switch 정확도(case 혼동행렬, 경계 검출)를 이 표지로 잰다.

## 부록 A. 파일 계약 (구현 언어와 무관, 가칭)

world 하나 = 디렉터리 하나. 같은 seed와 생성기 판이면 모든 파일의 hash가 같다.

| 경로 | 읽는 쪽 | 내용 |
|---|---|---|
| learner/stream.obs.jsonl, learner/stream.doc.jsonl | 학습자, arm | 세션과 조각: session, seq, piece_id, text |
| learner/questions.jsonl | 학습자 | item_id, question, options(선택 모드에서만 쓴다) |
| oracle/world.json | evaluator | 잠재 구조: context, schema, 규칙표 또는 그래프, 원자 문장 목록(id, 종류, 값, 시각) |
| oracle/pieces.jsonl | evaluator | 조각마다 문장 id, context, schema, family, case, delta, boundary, session_aligned |
| oracle/items.jsonl | evaluator | 문항 레코드 전체(5.1), gold_by_cell, valid_cells |
| oracle/oracle_ctx/ | evaluator | 문항마다 oracle context(min, conflict, +k, doc) 텍스트 |
| oracle/audit.json | evaluator | 감사 결과(7.3, 5.8 realized quota, 3.5 token 길이) |
| manifest.json | 모두 | 9.6 |

## 7. 분할과 누수 (D6)

### 7.1 분리 단위

| 단위 | train(P1 바깥 loop 학습) | dev | sealed | 규칙 |
|---|---|---|---|---|
| world seed | 서로소 범위 | 서로소 범위 | manifest hash에서 파생(9.6) | 같은 seed는 한 split에만 |
| 이름 어휘 | 두음 집합 A | 두음 집합 B | 두음 집합 C | 세 집합은 서로소. Person, Place, Thing, Verb 어간 모두 이 규칙(3.4) |
| D template bank | bank A | bank B | bank C | 문장 틀이 서로 다름(4.1) |
| Q template bank | bank Qa | bank Qb | bank Qc | 세 split의 D bank와도 다름 |
| 규칙표(F1)와 그래프 모양(F2) | 표 hash 목록 | 표 hash 목록 | 표 hash 목록 | split 사이에 같은 canonical hash 금지. canonical = role, verb, outcome 이름을 지우고 표의 형태를 정규화한 것 |
| 값 어휘(role 6, outcome 12, badge 10) | 공유 | 공유 | 공유 | 실제 단어라 나눌 수 없다. 결과 어휘의 빈도 prior는 L2 점검이 잡는다 |
| 구조 family | F1, F2 | F1, F2, F3(u4와 선택 실험) | F1, F2, F3(u4) | F3은 train에 절대 넣지 않는다 |
| 근거와 정답의 쌍 | | | | 어떤 split의 문항 정답도 다른 split의 학습 자료에 쓰지 않는다 |

### 7.2 같은 구조 family가 학습과 평가에 걸칠 때

| 허용 | 금지 |
|---|---|
| F1과 F2가 train, dev, sealed에 모두 있다. 학습(P1)은 「같은 family의 새 세계」에서의 일반화를 겨냥한다 | 같은 world seed가 둘 이상의 split에 있다 |
| 같은 값 어휘(role, outcome, badge)와 같은 문법 | 이름, Verb 어간, 규칙표, 그래프 모양이 split 사이에 겹친다(canonical hash 일치 포함) |
| 같은 생성기 코드 | 평가의 Q 틀이나 D 틀을 train에 쓴다. 평가 문항의 정답이나 근거를 train 문서로 되돌려 쓴다 |
| 주장 범위: 「이 family의 새 세계」 | 「새 구조에 일반화한다」는 주장을 F1, F2의 결과로 한다. 그 주장은 F3(held-out)에서만 할 수 있다 |

F3 정의(예약, 이 조사는 예시를 만들지 않았다): 순서 family. context는 줄(queue). 문장 「{A} stood before {B}.」. 규칙은 전이성. 질문 「Who stood first, {A} or {B}?」. 용도: (가) u4 문항(D에 F3 문장이 없는데 F3의 관계를 물음), (나) P1의 선택 실험으로 D에 F3 context를 넣어 형성 경로를 시험. train에는 절대 없다. 한계: dev에서 F3을 쓰는 순간 설계자는 F3를 본 것이다. 방법 개발에서도 한 번도 안 본 구조는 아니다. 진짜 미지의 구조가 필요하면 F4를 manifest에 hash만 예약하고 sealed 뒤에 공개한다(13절의 결정 후보).

### 7.3 누수 점검표 (모두 dev에서 먼저 돌리고 결과를 manifest에 넣는다)

| ID | 점검 | 방법 | 통과 기준(자리표시자) |
|---|---|---|---|
| L1 | 사전 지식(`base` blind arm) | D 없이 같은 프롬프트로 묻는다. 기반마다 생성 모드와 선택 모드 | 답 가능 문항의 정확도가 chance + [0.05] 이하 |
| L2 | 선택지만 보고 맞히는 shortcut | 선택지 집합만으로 정답을 예측하는 작은 분류기(예: 선택지 값의 빈도, 글자 수, 값 어휘 one-hot의 logistic regression, 작은 LM 미세조정)를 train 문항으로 학습하고 dev 문항에서 평가(S215 §2의 방법) | 정확도가 0.25 + [0.05] 이하. 넘으면 선택지 구성을 고침 |
| L3 | 표면 휴리스틱 baseline | majority-by-type, copy-first, last-mention(질문의 개체와 함께 나온 후보 중 가장 마지막에 언급된 값), freq-D(D에서 가장 자주 나온 후보), cue-co-occurrence(질문의 개체와 같은 조각에 나오는 후보), random, always-hold | revise의 last-mention <= [0.60], combine, transfer, revise의 cue-co-occurrence <= [0.40], freq-D <= chance + [0.10]. recall의 cue-co-occurrence는 높아도 된다(그것이 회수다). 높으면 질문이 한 조각 어휘 검색으로 풀린다는 표시로 보고 |
| L4 | template 누수 | 문장 틀을 slot으로 정규화해 D bank와 Q bank, split 사이의 4-gram 일치를 계산 | D와 Q 사이 일치 0. split 사이 D 틀 hash 일치 0 |
| L5 | 이름 누수 | 이름 문자열과 첫 token의 split 사이 일치 | 문자열 일치 0. 첫 token 일치율은 보고만 한다 |
| L6 | 파라미터 지식 | 근거 문장의 앞 절반을 주고 나머지를 완성하게 하는 probe(docs/18 §3.6)를 D 없이 | 정확 일치 [0.05] 이하 |
| L7 | 공개 저장소와 생성기 코드가 제품 모델의 학습 자료에 들어갈 위험 | 저장소가 공개다. sealed 어휘와 template bank는 manifest hash 파생 seed 없이는 재현되지 않지만 코드와 template bank는 공개된다 | 기준 없음. 결과에 「이 평가의 sealed cohort는 manifest의 valid_for_models_before 날짜 이전에 학습이 끝난 모델에만 유효하다」를 붙이고 새 모델에는 새 cohort를 쓴다 |
| L8 | 제품 agent sandbox | 빈 실행 디렉터리, 도구 허용 목록(그 디렉터리 안의 파일 읽기 쓰기), 네트워크 없음, 저장소 경로 접근 불가, 제품의 자동 기억 기능 끄기. 환경 통제의 소유자는 별도 조사다 | 도구 호출 로그에서 디렉터리 밖 접근 0건. D 없이 묻는 `base-agent`가 바닥 |
| L9 | oracle 경로 접근 | runtime 프로세스에서 oracle 경로를 열어 본다 | 접근 거부, 로그 0건 |
| L10 | split 사이 중복 세계 | canonical hash(표, 그래프 모양)의 중복 | 0 |
| L11 | 선택지 token 길이 | 문항별 선택지의 최대 최소 token 수 차이 | 차이 <= 1인 문항 비율을 보고. 위반 문항은 모든 층에서 제외(기계적 기준) |
| L12 | 식별 가능성 audit(docs/08 §7) | 문항마다 근거 문장 집합이 정답을 함의하는지, 그리고 정답이 둘 이상이 아닌지를 replay로 확인 | 모호 문항 0건. 모호하면 버린다(「모호 사례로 보존」이 아니라 이 평가에서는 버린다. 단 unknown은 정답이 hold이므로 대상 아님) |

L1이 무너지면(base가 바닥이 아님) 그 칸의 값 어휘나 template을 dev에서만 조정한다. 통과 전에는 봉인하지 않는다(docs/18 §3.6).

## 8. 채점과 지표 (D7)

### 8.1 readout 모드

| 모드 | 입력 | 점수 | 쓰는 곳 | 약점 |
|---|---|---|---|---|
| gen (헤드라인) | context + 질문. 선택지 없음 | 5.1의 결정론 매칭 | 모든 층(8B, 1.7B, 135M, 제품 agent) | 135M이 형식을 못 지키면 바닥 효과 |
| choice-gen | 선택지를 보임. 값을 고르게 함 | 5.1의 매칭(선택지 안의 값만 인정) | 보조 | 선택지 shortcut(S215) |
| choice-pmi | 선택지 5개의 log likelihood | PMI_DC(아래) | 135M의 보조 readout. loglik 접근이 있는 기반에서만 | 생성 능력이 아니라 판별 능력(S215 §3.1: cloze 채점은 사람 평가와 거의 독립) |

choice-pmi 점수(제안, S216 §3.2): score(y) = sum_t log p(y_t given ctx, Q, "Answer:", y_{&lt;t}) - sum_t log p(y_t given "Answer:", y_{&lt;t}). 「Answer:」가 domain premise다. 보조로 길이 평균 점수와 원시 합계를 같이 낸다. 「not stated」도 같은 식으로 점수화한다. 선택지 순서는 문항 seed로 고정하고, 순서를 바꾼 재채점으로 순서 민감도를 재보고한다.

헤드라인 규칙: 헤드라인은 gen이다. 어떤 (기반, 칸)에서 gen의 oracle 천장이 gate(5.7)를 통과하지 못하고 choice-pmi의 천장은 통과하면, 그 칸에서만 choice-pmi를 헤드라인으로 쓴다. 이때 칸 이름에 「선택 모드(판별 능력)」를 붙인다. 이 규칙은 manifest에 봉인한다.

응답 범주(docs/18 §3.5를 이어받아 나눔)

| 범주 | 정의 |
|---|---|
| correct | 정답 |
| wrong(오답 유형) | 값이 정답이 아님. 유형은 아래 표 |
| hold_appropriate | unknown 문항에서의 hold(5.6의 세 하위범주 포함) |
| hold_spurious | 답 가능 문항에서의 hold |
| format_fail | 여러 값, 값 없음, 빈 응답(재시도 1회 뒤) |
| unavailable(불가) | 방식이 그 분량에서 성립하지 않음(예: `ctx-full`의 한도 초과). 0점이 아니다 |
| INVALID | 예산 또는 장부 위반(docs/18 §4.2) |

오답 유형(값에서 사전을 통해 자동 분류)

| 유형 | 정의 | 어느 문항에서 |
|---|---|---|
| stale | 고쳐지기 전 값(superseded_stmts의 값) | revise |
| lure-context | 다른 context의 같은 surface의 값 | recall, combine, revise, transfer |
| lure-role / lure-cell | 같은 context의 다른 role 또는 다른 칸의 값 | combine, transfer |
| lure-surface | 근접 이름 개체의 값 | combine, unknown |
| lure-inverse | 관계 방향이 반대인 사람 | recall(r-edge) |
| lure-memory | D에 나온 값을 베낌(질문이 새 값을 줄 때) | transfer(t-premise) |
| lure-nearest | unknown에서 nearest의 값 | unknown |
| neutral / other | 그 밖의 값, 어떤 사전에도 없는 문자열 | 모두 |

### 8.2 지표와 표의 모양

기본 단위: world w, 기반 b, arm a, 분량 칸 s, 렌더링 r, 과제 유형 k. acc(w, b, a, s, r, k) = 그 칸에서 유효한 유형 k 문항들의 정답 비율. 헤드라인 값은 world를 단위로 평균한다(9.1).

| 구분 | 지표 | 정의 |
|---|---|---|
| 주 지표 | 유형별 정답률 | acc_recall, acc_combine, acc_revise, acc_transfer. 한 점수로 합치지 않는다. 보조로 네 유형의 단순 평균(macro) |
| 보조 | 오답 유형 비율 | 문항 전체에 대한 비율: stale_rate(revise), lure_context_rate, lure_surface_rate, lure_memory_rate, other_rate. 조건부(오답 중)도 병기 |
| 보조 | hold와 되묻기 | unknown 정확도, spurious_hold_rate, confab_rate, confab_nearest_rate, ask_back_rate, estimate_rate, format_fail_rate |
| 분량 곡선 | acc 대 칸 s | 같은 문항(core)의 곡선과 칸에서 유효한 전체 문항의 곡선을 따로 그린다. 비율 축(0.25W, 0.85W, 2W, ...)과 절대 token 축을 함께(D-67) |
| 유지 | 8.3 | |
| 간섭 | 8.4 | |
| 전이 | acc_transfer와 구조 재사용 갭 G(11) | |
| 장부 | 다섯 값 | LLM 호출 수, 호출마다 context 길이, e2e 시간(투입과 과제 구간 분리), 총 token, 과제 달성(위 지표) (docs/18 §5.1) |

표 8-A (arm x 분량 칸 x 렌더링 x 범위 한 행)

| 열 | 내용 |
|---|---|
| 행 키 | 기반, arm, 분량 칸, 렌더링, 범위(게이트 통과 / 전체) |
| n | 세계 수, 유효 문항 수 |
| 과제 달성 | acc_recall, acc_combine, acc_revise, acc_transfer(각 [95% 구간]), macro, unknown 정확도 |
| 오답과 보류 | stale, lure_context, lure_surface, confab, spurious_hold, format_fail, ask_back |
| 호출 | 투입 구간 호출 수, 과제 구간 호출 수(질문당 평균과 P95) |
| context 길이 | 호출마다 최대, P50, P95, W 대비 비율 |
| token | 입력 합, 출력 합(투입, 과제 구간 분리) |
| e2e | 투입 구간 시간, 과제 구간 시간, 질문당 지연 P50, P95 |
| 저장 | arm state 크기(bytes) |

빈 칸 규칙: 「불가(한도 초과)」, 「INVALID」, 「N/A(gate 미통과)」는 0으로 쓰지 않는다. 지표에 구간을 붙일 수 없으면(세계 수 4 미만) 개별 세계 값을 그대로 나열한다.

표 8-B 분량 곡선: arm x 유형 x 칸(core 문항). 표 8-C 바닥과 천장: base, trivial baseline 7종, oracle-min, oracle-conflict, oracle+k를 같은 칸에서. 표 8-D 유지, 간섭, 전이, G.

바닥과 천장의 정의

- 바닥: `base`(D 없음) 정확도. chance(선택 모드 0.2, 생성 모드는 이론상 0이지만 `base`가 우연히 맞히는 비율을 잼). trivial baseline(7.3 L3)의 정확도. 바닥에 붙은 지표는 판정에 쓰지 않는다.
- 천장: oracle-min(revise는 oracle-conflict)의 정확도. 천장에 붙은 지표도 판정에 쓰지 않는다.
- 정규화 점수 (acc - 바닥) / (천장 - 바닥)은 보조다. 천장 - 바닥 < 0.2이면 계산하지 않는다.

### 8.3 유지 (앞에 넣은 정보의 정답률이 뒤 정보 투입 뒤에도 유지되는가)

- 정의 (가): core 문항(band 0)의 정답률을 분량 칸 사이에서 비교한다. 같은 근거, 같은 정답이므로 칸 사이의 차이는 같은 정보를 더 긴 D 뒤에서 쓰는 능력의 변화다. 온라인으로 처리하는 arm은 기준 시간선을 한 번 읽고 칸 경계(조각 경계)에서 state를 복사해 문항을 묻는다(snapshot). 인과적 처리이므로 snapshot의 결과는 그 칸의 D만 읽은 결과와 같다. 비용이 크게 줄어든다(12절).
- 정의 (나, P1, 선택): 세션 j가 끝난 뒤 fork_probe로 근거가 g세션 이상 오래된 문항을 묻는다. g = 1, 2, 4, 8. 학습하는 군에서 「뒤 정보가 앞 정보를 지우는가」를 직접 본다.
- 획득 조건: 2026-11-22 기록 A3는 처음부터 못 배운 것을 망각으로 세지 않는다고 했다. 유지는 칸 `in`에서 맞힌 core 문항(acquired)에 한정한 값과 전체 core 값을 둘 다 낸다. 앞의 것은 첫 시점에서 맞힌 것으로 고르므로 회귀 효과가 섞인다고 명시한다.

### 8.4 간섭 (조절 뒤 다른 schema의 정답률 변화)

- oracle이 간섭 쌍 목록을 가진다: (A, B) = B가 A의 표면 lure를 가진 context(F1에서 같은 (role, verb)가 다른 결과, F2에서 근접 이름). world마다 최대 4쌍.
- 반사실 stream D' : B 쪽 조각을 같은 크기의 표면이 서로소인 context B'로 바꾼다. 길이를 맞추므로 분량의 효과가 아닌 lure 때문의 간섭만 남는다. 한 world에 반사실 stream 하나(모든 쌍을 한꺼번에 바꿈).
- 지표: delta_int(A) = acc_A(D) - acc_A(D'). 문항은 A를 묻되 근거가 바뀐 context에 걸리지 않는 것(world당 최대 8개). 음수이면 간섭이다. arm마다, world마다 쌍으로 계산한다.
- 비용: world당 stream 하나 더. 모든 world에 돌리지 않고 dev pilot과 sealed의 부분집합(예: 세계 1/4)에서 한다.
- P1(학습하는 군)의 직접 측정: 조절 사건(context B에서의 수정) 전후에 fork_probe로 A의 문항을 묻는다. delta = acc_A(전 fork) - acc_A(후 fork), 같은 state에서 복사본이므로 문항 쌍 비교가 된다. 이 측정은 간섭 외에 일반 망각도 섞인다. 반사실 쌍과 함께 쓴다.

### 8.5 transfer

acc_transfer는 5.5의 t-new-entities와 t-premise를 따로 낸다(t-iso는 11절). lure 오답 비율을 함께 낸다. transfer의 이득을 schema의 증거라고 쓰지 않는다.

## 9. 통계와 사전 명세 (D8)

### 9.1 비교 단위와 쌍

- 반복 단위는 world다. 한 world의 문항은 D를 공유하므로 독립 표본이 아니다. 같은 world에 모든 arm이 같은 문항을 푼다.
- world 안 요약: 유형 k, 칸 s, 렌더링 r마다 acc(w, ...) = 유효 문항의 정답 비율. world를 모두 같은 가중으로 평균한다. (문항 수 가중은 민감도 분석.)
- 쌍 차이: d_w = acc(w, arm A) - acc(w, arm B). 같은 문항, 같은 world. 렌더링 두 개는 world 안에서 평균하는 것을 기본(pooled)으로 하고, 렌더링별 대비는 2차로 둔다.
- 비율 지표(ask_back_rate 등 조건부 분모)는 비율의 합(분자 합 / 분모 합)으로 추정하고 world를 다시 뽑아 구간을 낸다.
- 「불가」 칸은 쌍 차이에서 빼고 개수를 보고한다. 0으로 쓰지 않는다.
- 시스템 sampling seed: 생성 단계(요약, 노트)가 sampling이면 n_seed = [3]개를 world 안에서 평균한다. greedy 단계는 1개다. 같은 원천 seed와 sampling seed는 분리한다(docs/18 §6.4).

### 9.2 구간과 판정 형식

- 구간: world를 복원 추출하는 percentile cluster bootstrap. 반복 수 B_boot = [10000]. bootstrap seed는 manifest에 둔다. split 안에서 F1 비율과 band 구성이 같게 층화한다.
- 판정 형식은 docs/18 §7.2의 A(대조 우위), B(보호), C(계약), D(비용-품질), E(기술)를 그대로 쓴다. A는 「평균 차이 >= [delta] 이고 다중 비교 보정 뒤 구간의 하한 > 0」.
- 다중 비교 보정(Holm): bootstrap p값 p_j = (min(#{d\*\_j <= 0}, #{d\*\_j >= 0}) x 2 + 1) / (B_boot + 1). primary 대비 K개의 p를 오름차순으로 놓고 Holm step-down(p_(i) <= alpha / (K - i + 1))으로 거부 집합을 정한다. 보정 전 구간도 같이 낸다. 통계적으로 유의하지 않음은 동등이 아니다(docs/08 §7).
- 효과 크기 하한 delta: [0.10] 제안(정답률 절대 차이). 보호 지표 한도 epsilon: [0.05] 제안(docs/18 §7.2 형식 B).

### 9.3 다중 비교의 처리

- primary 대비 목록은 manifest에 고정하고 K <= 16이다.
- P0 기본 목록(제안): `np0` 대 {`agent`, `rag`, `ctx-compact`} x {recall, combine, revise, transfer} = 12개. 칸 near, 렌더링 pooled, 기반 하나(층 (ii)의 1.7B 또는 8B), 게이트 통과 문항. V0-28에 대응한다.
- P1 기본 목록(제안): Melete 대 HOPE(Sleep), Melete 대 같은 기반에서 가장 강한 Transformer arm, x 네 유형 = 8개 + 보호 지표(unknown의 정확도 하락 없음, spurious_hold 증가 없음) 2개.
- 다른 칸(in, over), 렌더링별, family별, 기반별 분석은 secondary. Benjamini-Hochberg(q = [0.10])로 보정해 「secondary」 표지를 붙여 보고한다. 목록에 없는 모든 분석은 「exploratory, 보정 없음」이라고 표시한다. 시도한 대비의 총 수를 장부에 남긴다.

### 9.4 최소 세계 수와 문항 수 (개발 pilot의 분산으로 정하는 방법)

절차(제안)

1. dev pilot에서 world 수 n_p >= [12], 모든 primary 대비에 대해 world 단위 차이 d_w의 표준편차 sigma_hat을 잰다. 같은 arm 쌍, 같은 칸, 같은 gate 통과 문항.
2. 상한을 잡는다: sigma_UB = sigma_hat x sqrt((n_p - 1) / chi2_{n_p - 1, 0.20}). n_p = 12이면 계수 약 1.25(어림, chi2(11)의 하위 20% 분위수 약 6.99를 쓴 값).
3. 필요한 world 수: n = ceil(((z_{1 - alpha / (2K)} + z_pi) x sigma_UB / delta)^2). alpha = 0.05, pi = 0.80(제안), K는 primary 대비 수(Bonferroni 첫 단계가 보수적인 바닥이다. Holm은 더 낮은 n으로도 된다).
4. 얻은 n을 manifest에 쓰고 사용자가 승인한다. sealed world 수는 n 이상으로 정한다.

계산 예(어림, 가정으로 시작하는 계획용): 한 world의 한 유형 정답률 차이의 sigma는 문항 수 q, 정답 확률 p, 두 arm 정오의 상관 rho에서 sigma ≈ sqrt(p(1-p)(2 - 2 rho) / q)다. near 칸의 유형당 문항 q = 10(5.8), p = 0.5, rho = 0.3이면 sigma = sqrt(0.25 x 1.4 / 10) = 0.187이고 0.19로 쓴다(세계 사이 이질성은 무시했으므로 하한에 가깝다).

| K | delta | z(1 - 0.05/(2K)) | z(0.8) | n = ((z + z) x 0.19 / delta)^2, 올림 |
|---|---|---|---|---|
| 1 | 0.10 | 1.960 | 0.842 | 29 |
| 4 | 0.10 | 2.498 | 0.842 | 41 |
| 12 | 0.10 | 2.865 | 0.842 | 50 |
| 12 | 0.15 | 2.865 | 0.842 | 23 |

(계산: K = 12, delta = 0.10: (3.707 x 0.19 / 0.10)^2 = 7.04^2 = 49.6, 올림 50.) 12절의 sealed 세계 수 low 40, base 80, high 160과 견주면 low는 K = 12에서 부족하고 base는 충분하다. 이 숫자는 pilot이 실제 sigma를 주기 전의 계획용이다. q가 core의 6뿐인 in 칸에서는 sigma가 0.24이고 같은 조건에서 n이 약 80이다(어림). 칸이 커지면 band 문항이 늘어 q가 커지고 sigma가 줄어든다(over4 칸에서 유형당 약 18개, sigma 약 0.14).

문항 수: near 칸에서 세계당 유형당 문항 q >= 10을 최소로 한다(core 6 + band 1의 4). 더 늘리는 것은 sigma의 세계 내 성분만 줄인다. 세계 수가 가장 큰 레버다.

gate 칸의 문항 수 n_min = 40은 dev worlds 전체에서 칸 하나가 모은 문항 수다.

### 9.5 제품 agent처럼 반복 비용이 큰 층의 최소 설계 (제안)

- 단위와 쌍: world. 같은 world와 같은 문항을 두 제품(Claude Code, Codex)과 S층의 arm에 준다.
- 규모 S(D가 W = 8192의 0.25, 0.85, 2배, 2K~16K token): 제품에게는 매우 짧다. 목적은 천장과 누수 확인이다(L8). 최소 설계: world 6개 x 세 칸 x 렌더링 1(관측) x 제품 2 = 36 run. D 읽기 token은 제품당 약 6 x 25.4K = 152K(칸 합 25,395 token x 6 world, 어림, 12절).
- 규모 L(제품 한도 근처, 100K~400K token)의 얇은 안은 12절.
- 한 run에서 문항을 한 번에 묶어 묻는다(최대 24문항, JSON 한 줄씩 「Answer:」 대응). 묶음 안의 문항 순서는 seed로 섞는다. 문항 사이 오염이 있는지 dev에서 한 world로 「묶음 24」 대 「단독」을 비교해 차이를 보고한다. 큰 차이면 묶음 크기를 줄인다.
- 반복: 비결정성을 재려고 2 world를 3번 되풀이한다. 반복 간 차이를 보고하고 그 외 run은 1번이다.
- 통계: world 수가 4~6이라 가설 검정은 하지 않는다. 형식 E(기술)로 보고한다. 개별 world 값을 모두 나열하고 범위와 평균, 선택적으로 bootstrap 구간(참고용)을 낸다. 「제품 A가 제품 B보다 낫다」는 쓰지 않는다.
- 기록: 제품 버전, CLI 버전, 날짜, 호출한 모델 문자열, 도구 허용 목록, 총 token(제품이 보고하는 만큼), wall 시간. 구독 한도를 쓰므로 금전 비용은 없지만 한도를 소비한다(실제 사용량을 장부에 남긴다).
- gate: L8(sandbox)이 통과하고 `base-agent`가 바닥일 때만 sealed 점수를 쓴다.

### 9.6 사전 명세 manifest와 봉인

manifest 필수 항목

| # | 항목 | 내용 |
|---|---|---|
| 1 | 가설과 대비 | gate_id, primary 대비 목록(arm 쌍, 유형, 칸, 렌더링 처리, 기반), 판정 형식 A~E, delta, epsilon, alpha, pi, Holm 대상 K |
| 2 | 생성기 | 코드의 git commit hash와 판, 모든 매개변수 표(3.2, 3.3, 4.3, 5.x, 6.x의 값), 이름 어휘 분할 hash, D template bank와 Q bank hash, 중립 문장 은행 hash, tokenizer 개정 hash와 이름 검사 설정과 단어 목록 hash |
| 3 | 분할 계획 | dev seed 목록, sealed seed 파생식, world 수, 분량 칸과 렌더링, band quota, 칸별 문항 수 |
| 4 | 프롬프트와 채점 | 프롬프트 틀 전문 hash, 답 추출 규칙, hold 정규식(엄격과 느슨), PMI domain premise, decoding 설정, 재시도 한도 r_max |
| 5 | arm 설정 | arm manifest hash, 예산 벡터와 허용오차 [tau_B], dev 조정 횟수 상한과 실제 횟수 |
| 6 | gate 결과 | theta_ceil, 기반과 모드별 칸 통과표, W_eff, 대체 규칙 적용 이력 |
| 7 | 통계 계획 | 단위, 추정량, B_boot, bootstrap seed, 보정, sigma_UB 계산의 입력과 n, n_seed, n_min |
| 8 | 지표 정의 | 「무너짐」 기준(정답률이 [q] 아래로 내려가는 첫 칸 또는 불가), 유지, 간섭 쌍과 반사실 규칙, 같은 품질 비용 [q\*] |
| 9 | 누수 점검 기록 | 7.3의 L1~L12 dev 결과와 통과 판정 |
| 10 | 분석 코드 | 분석 스크립트와 보고서 템플릿의 commit hash. 금지 문구 목록(docs/09 §3 문구 규칙: 「schema가 형성됐다」 등) |
| 11 | 유효 범위 | valid_for_models_before 날짜(L7), 「이 정보 원천, 이 모델, 이 분량 단계, 이 seed 집합에서」 범위 태그 |

봉인 절차(제안)

1. dev에서 gate, sigma, 누수 점검을 모두 끝내고 manifest 초안을 만든다. 구현자와 다른 검토자가 검토한다. 사용자가 승인한다(docs/18 §7.2).
2. manifest를 정규 JSON(UTF-8, 키 정렬, 불필요한 공백 없음, 숫자는 십진 문자열)으로 직렬화하고 SHA-256을 구한다 = manifest_hash.
3. manifest_hash를 공개 저장소의 commit 또는 tag에 올린다. commit 시각이 봉인 시각이다(git 기록이 외부 시계 역할).
4. sealed seed를 manifest_hash에서 파생한다: sealed_seed_i = SHA-256(manifest_hash 바이트 + "sealed" + i)의 앞 8바이트. 이 값은 manifest_hash를 알아야만 계산되므로 sealed cohort는 봉인 뒤에만 만들 수 있다(docs/18 §7.2의 「봉인 hash의 시각이 sealed cohort 생성 기록보다 앞선다」를 구조로 강제한다).
5. evaluator는 manifest_hash와 tag가 없거나 파일 hash가 맞지 않으면 sealed 실행을 거부한다.
6. sealed readout은 한 번이다. 읽으면 cohort는 소진된다(docs/08 §7 fresh locked cohort). 새 주장은 새 manifest(새 hash)와 새 cohort다. 새 manifest는 sealed seed를 자동으로 다르게 만든다.

### 9.7 결과를 본 뒤 바꾸면 안 되는 것과 바꿔도 되는 것

| 바꾸면 안 되는 것(봉인 항목) | 바꿔도 되는 것(기록 후, 새 gate_id가 아님) |
|---|---|
| primary 대비 목록, 판정 형식, delta, epsilon, alpha | 그림과 표의 배치, 색 |
| gate 칸 정의와 theta_ceil, 통과표 | 「exploratory」 표지를 단 추가 분석(결과 문구에 보정 없음 명시) |
| 문항 포함과 제외(모든 제외는 7.3 L11, L12 같은 기계적 기준만) | 결과와 무관함을 증명할 수 있는 오류 수정(재현하는 실패 시험을 먼저 추가하고 그 commit hash를 기록. 수정 뒤 재실행은 새 gate_id의 새 cohort) |
| arm 설정, 프롬프트 틀, 답 추출 규칙, hold 정규식 | |
| world 수, 칸, 렌더링, band quota | |
| B_boot, bootstrap seed, Holm 대상 목록 | |
| 「무너짐」 기준 q, 같은 품질 q\*, 유지와 간섭의 정의 | |
| 어떤 지표를 primary로 보고하는가 | |

고치면 새 gate_id를 만들고 이전 gate는 FAIL 또는 INCONCLUSIVE로 남긴다(docs/18 §7.2). sealed 점수를 반복 조회해 고치지 않는다. 시도한 가설 수, dev 반복 수, arm별 조정 횟수를 원장에 남긴다(docs/18 §4.2, docs/08 §7).

## 10. 배포 전 학습 비교(TR-1A)에 쓰는 법 (D9)

같은 D를 미세조정 자료로 줄 때, 평가는 같은 문항 묶음을 D 없이 묻는다(closed-book). 이 절은 P1-T24(공통 checkpoint 위의 추가 학습)가 쓰는 자료의 형식과 probe와 장부를 정한다. 학습 recipe 자체(learning rate, adapter 등)는 다른 조사의 몫이다.

### 10.1 학습 자료의 형식 (허용과 금지)

| 조건 | 자료 | 허용 | 비고 |
|---|---|---|---|
| raw (주 조건) | D의 조각이나 문서를 그대로. 순서와 날짜 표시 포함. 다음 token 예측 | 모든 군과 arm | Melete가 받는 시간순 stream과 같은 정보. 동등 정보 비교의 기본 |
| reformat | 같은 원자 문장을 다른 렌더링이나 같은 split 안의 다른 D bank로 프로그램이 다시 렌더링. 문장 순서 섞기 가능. 새 사실 없음 | Transformer의 강한 변형(KUP의 rephrase 대조, §4)과 다른 군 모두 | LLM이 바꿔 쓰지 않는다(누수). 장부에 「정보량 같음, 노출 형태 다름」 표시 |
| qa | 같은 사실에 대한 질문-답 쌍(학습용 Q bank Qa. 평가 Q bank와 서로소) | 별도 조건 「sup+」 | 추가 감독이다(2026-11-22 기록 §3). 동등 정보 헤드라인에 쓰지 않는다 |

금지: 평가 Q bank의 문장이나 평가 문항의 정답을 학습 자료에 쓰기. dev와 sealed의 문항 정답을 train 자료로 되돌려 쓰기. 자료를 만드는 데 현대 LLM을 쓰기.

평가 방식: closed-book 생성 모드(헤드라인)와 선택 모드. 같은 프롬프트 틀, D 없음. 열린 책(D를 context에 같이 줌)은 참조로만 낸다. 학습한 모델이 D를 context에서도 쓸 수 있는지는 별개이므로 따로 보인다.

세계 단위: (가) world마다 초기 checkpoint에서 따로 학습(주). 반복 단위가 world다. (나) 여러 world를 합쳐 한 번에 학습(KUP의 1000 entity 방식과 비슷한 지식 묶음). 결과는 world로 cluster해서 구간을 낸다. (가)가 쌍 비교에 깨끗하고 (나)가 현실에 가깝다.

분량: 분량 칸(5.8)은 학습 때는 「정보량」이다. 칸 s의 학습 자료는 기준 시간선의 prefix N_D(s)다. 평가 문항은 그 칸에서 유효한 것이다. 칸이 커져도 context 한도는 제약이 아니다.

### 10.2 기존 능력의 변화(간섭)를 재는 probe 구성

| probe | 내용 | 값 | 비교 기준 |
|---|---|---|---|
| P-a 일반 LM 손실 | D와 무관한 공개 말뭉치 보류 구간(약 100K token, 고르는 것은 다른 조사의 몫) 평균 손실 | 학습 전후 차이 | 학습 전 checkpoint |
| P-b cloze 지식 | HellaSwag, ARC-Easy, PIQA 각 500문항 부분집합을 PMI_DC로 채점(8.1). 참고: 135M-Instruct 모델 카드의 보고값 HellaSwag 40.9, ARC 37.3, PIQA 66.3(공개 페이지, 설정이 다를 수 있다) | 정확도 변화 | 학습 전 checkpoint |
| P-c 문맥 안 사용 능력 | 학습에 쓰지 않은 별도 probe world(dev 전용)의 oracle-min 문항 정확도 | 변화 | 학습 전 checkpoint. 「D를 문맥에서 쓰는 능력」이 학습 때문에 깨졌는지를 본다 |
| P-d world 사이 망각 | world A를 학습한 뒤 world B를 학습하고 A의 closed-book 정확도 | A 정확도의 감소 | A만 학습한 checkpoint |
| P-e 사전 편향 | 학습하지 않은 새 world에 대한 `base` blind 정확도 | 변화 | 학습 전. 결과 어휘(glowed 등)에 대한 편향이 생겼는지 |
| P-f 형식 | 생성 모드의 format_fail 비율 | 변화 | 학습 전 |

허용 변화의 한도 [epsilon_probe]는 dev에서 정해 봉인한다. probe는 세 군에 같은 문항, 같은 채점으로 돌린다.

### 10.3 노출량 장부

| 필드 | 뜻 |
|---|---|
| n_pieces, n_statements, N_tokens | 외부 고유 경험(2026-11-22 기록 §3의 N). 같은 조각의 재읽기는 N을 늘리지 않는다 |
| tokens_seen, epochs, optimizer_steps, replay_ratio | 학습 노출량. replay와 재읽기를 포함 |
| 학습 가능 parameter 수, adapter 크기, 학습률 일정 | |
| 조건 표지 | raw, reformat, qa, 그리고 reformat의 변형 수 |
| 추가 감독 여부 | qa이면 예 |
| 계산 | 장치 시간, wall, 최대 메모리 |
| 모델 선택 예산 | 하이퍼파라미터 탐색 횟수(arm마다 같은 횟수 상한, docs/18 §4.2) |

같은 N에서의 정확도와 같은 tokens_seen에서의 정확도를 둘 다 낸다(2026-11-22 기록 §3). 정확도 대 tokens_seen 곡선은 epoch 격자 {1, 3, 10, 30}(dev에서 격자를 정하고 sealed에서는 격자를 바꾸지 않는다)에서 그린다.

## 11. B Schema의 B1과 B2(탐색)에 쓰는 법 (D10)

출처: 2026-11-22 기록 §5. 이 절의 결과는 탐색(등급 2 이하)이고 「schema가 형성됐다」는 쓰지 않는다(docs/09 §3 문구 규칙 6, P1-T25).

### 11.1 B1 (같은 경험 뒤 설명을 뺀 인출)

- 대응: E(환경) = (context, role, verb) 또는 (house, 구성원). K(지식) = 결과 또는 badge. 경험은 E와 K를 함께 준다(F1 stated의 Customs 문장, 또는 INST). B1 질문은 E만 주고 K를 묻는다(질문에 규칙 문장이 없다). 즉 stated 조건의 recall과 combine 문항이다. 새 문항이 필요 없다.
- teaching과 induction의 대비(2026-11-22 기록 §5): 같은 잠재 사실을 stated와 induced로 주는 두 조건. 같은 렌더링 안에서 가르려면 3.6의 dev 전용 두 칸(관측+stated, 문서+induced)이 필요하다. B1의 보조 지표 = acc(stated) - acc(induced).

### 11.2 B2 (새 개체, 같은 관계 구조의 전이)와 관련 이력 대 무관 이력

목적: 이전 이력의 구조가 새 context의 학습을 빠르게 하는가를 표면을 맞춘 대조로 본다.

F1 규칙 유형 tau(3.2): role-only(결과가 role만으로), verb-only(verb만으로), joint(임의).

세계 구성(단일 family F1 세계, 짧은 stream)

- 이력 context H: n_H = 12개 INST. role 2개, verb 3개, 6칸.
- 대상 context T: 새 장소, 새 사람, 새 사물, 새 role과 새 verb와 새 결과 어휘(전부 새 표면). 같은 것은 규칙 유형 tau_T 하나. 관측은 n_T in {0, 1, 2, 4}개 INST.
- 문항: T의 아직 안 본 칸을 묻는다(n_T마다 world당 4문항). 정답은 tau_T로 정해진다.

조건 3종(같은 world, 같은 T, 같은 문항)

| 조건 | H | 비고 |
|---|---|---|
| H_rel | tau_H = tau_T | 관련 이력 |
| H_unrel | tau_H != tau_T | 무관 이력. H_rel과 같은 이름 어휘, 같은 문장 틀, 같은 길이. 다른 것은 결과를 배정하는 규칙의 형태뿐이다(결과 어휘와 칸 수는 같다). 단순히 정답 표지를 섞어 과제를 망가뜨린 대조가 아니다(2026-11-22 기록 §5) |
| H_none | 없음 | 같은 길이를 F2 context 조각(다른 family)으로 채워 길이와 위치 효과를 맞춤 |

지표(2026-11-22 기록 §5의 G): G_rel-unrel(n_T) = acc_T(n_T given H_rel) - acc_T(n_T given H_unrel). G_rel-none, 같은 품질 [q]에 이르는 n_T의 최솟값(N\*).

식별 가능성 audit: 문항마다 「관측된 n_T개 칸만으로 tau_T와 정답이 논리적으로 정해지는가」를 계산한다. n_T = 1이면 role-only와 joint를 구별할 수 없어 정해지지 않는다. 그런 문항은 「prior 의존」이라고 표시하고(모호 사례) 보고에서 따로 센다. G가 이런 문항에서 나온다는 사실이 이 시험의 의미다: G는 이력이 준 구조의 prior를 쓰는 정도를 잰다. 논리적으로 필연인 추론이 아니라서 「schema가 형성됐다」의 증거가 아니다.

B2 비용: world당 stream 3개(조건 3종). 짧다(이력 12 INST + 대상 n_T INST 약 300 token).

이 시험의 통계 단위도 world다. 같은 world에서 세 조건의 차이를 쌍으로 구한다.

### 11.3 이 시험이 아직 잴 수 없는 것

- B3(조합 전이), B4(부적합 감지), B5(복귀)는 P2~P3의 몫이다. B5(A-B-A)는 8.3의 복귀 context로 일부 읽을 수 있다.
- 인과 개입(wrong-schema swap 등)은 P1의 모델 구조가 정한다(다른 조사).

## 12. 규모안 (D11)

### 12.1 가정과 계산식

W = 8192(SmolLM2-135M-Instruct, 1.7B-Instruct의 HF config max_position_embeddings. 공개 페이지). 분량 칸의 D token: in 0.25W = 2048, near 0.85W = 6963, over2 2W = 16384, over4 4W = 32768, over8 8W = 65536. 렌더링과 tokenizer가 달라도 칸은 token으로 정의한다(5.8). context당 token(3.5의 어림): 관측 304, 문서 약 369(F1 408과 F2 330의 평균). context당 문장 약 16개.

한 world가 분량 칸과 렌더링 칸을 모두 낸다(기준 시간선의 prefix, 5.8). 그러므로 world 수는 docs/18 §8.2와 같은 low/base/high를 쓴다.

### 12.2 칸별 크기(어림)

| 칸 | N_D(token) | context 수(관측 / 문서) | 문장 수(관측 / 문서) | 칸의 문항 수(관측 축) |
|---|---|---|---|---|
| in | 2048 | 6.7 / 5.6 | 108 / 89 | 28 |
| near | 6963 | 22.9 / 18.9 | 366 / 302 | 47 |
| over2 | 16384 | 53.9 / 44.4 | 862 / 710 | 66 |
| over4 | 32768 | 107.8 / 88.8 | 1725 / 1421 | 85 |
| over8 | 65536 | 215.6 / 177.6 | 3449 / 2842 | 104 |

(계산: context 수 = N_D / 304 또는 N_D / 369, 문장 수 = context 수 x 16. 계획용 어림이며 tokenizer 보정 뒤 다시 계산한다.)

이름 수요: over8 칸에서 관측 약 216 context x (장소 1 + 사람 5 + 사물 4 + 근접 이름 등)가 약 2,200개다. 3.4의 split당 이름 수(dev, sealed 각 약 44K)보다 훨씬 작다.

### 12.3 세 가지 안 (규모 S)

| 안 | 분량 칸 | 렌더링 | dev world | sealed world | world당 문항 평가 수(모든 칸 합, 렌더링 1개) |
|---|---|---|---|---|---|
| 작게 | in, near, over2 | 관측과 문서 | 10 | 40 | 28 + 47 + 66 = 141 |
| 기준 | in, near, over2, over4 | 관측과 문서 | 20 | 80 | 141 + 85 = 226 |
| 크게 | in, near, over2, over4, over8 | 관측과 문서 | 40 | 160 | 226 + 104 = 330 |

세계 수는 docs/18 §8.2의 low, base, high와 같다. 차이: docs/18 §8.2는 over 칸을 안마다 2W, 4W, 8W 하나로 두었다. 이 명세는 nested prefix라 큰 안이 작은 칸을 모두 포함한다(각 칸이 같은 world의 prefix).

| 안 | world 수(dev + sealed) | D token 합(모든 칸, 렌더링 2개, arm 하나가 칸마다 처음부터 읽을 때) | D token 합(온라인 arm이 기준 시간선을 한 번 읽고 칸 경계에서 snapshot할 때) | arm 하나의 문항 평가 수(렌더링 2개) | `ctx-full`의 입력 token 합(in과 near 칸만 성립) |
|---|---|---|---|---|---|
| 작게 | 50 | 2.54M | 1.64M | 14,100 | 약 40.0M |
| 기준 | 100 | 11.63M | 6.55M | 45,200 | 약 79.9M |
| 크게 | 200 | 49.48M | 26.21M | 132,000 | 약 159.8M |

계산: 작게 = world 50 x 렌더링 2 x (2048 + 6963 + 16384 = 25,395) = 2.54M. snapshot = 50 x 2 x 16,384 = 1.64M. 문항 평가 = 141 x 2 x 50 = 14,100. ctx-full 입력 = (28 x (2048 + 200) + 47 x (6963 + 200)) = 399,605 token/world/렌더링 x 2 x 50 = 39.96M(질문 틀 200 token 가정, prompt prefix 캐시는 반영하지 않음). 기준과 크게도 같은 식이다. 이 표는 arm에 곱하는 수를 주지 않는다. 호출 수와 token은 docs/18 §8.3의 arm별 가정으로 다시 곱해야 하며, 그 가정의 「조각 100 token」은 3.5에 따라 렌더링별로 고쳐야 한다.

snapshot의 이점: 온라인으로 처리하는 arm(`rag`, `agent`, `np0`, `ctx-compact`, P1의 HOPE(Sleep)와 Melete)은 기준 시간선을 한 번 읽고 칸 경계마다 state를 복사해 문항을 묻는다. 큰 칸일수록 절감이 크다(크게 안에서 47%). `ctx-full`은 상태가 없어 이 절감이 없다.

### 12.4 규모 L(제품 agent의 한도 근처, 100K~400K token)의 얇은 안

- 칸: 제품 한도 W_R에 대한 비율 0.85와 2(0.25는 뺌). W_R = 200K를 가정(어림, 제품 한도는 다른 조사의 값을 쓴다). N_D = 170K, 400K token.
- 이 token을 채우는 세계: 관측 약 560 \~ 1,320 context, 문서 약 460 \~ 1,080 context. 이름 수요 약 14K는 sealed 이름 수 약 44K 안에 있다.
- 문항: 0.85 칸 47개, 2 칸 66개(5.8의 band와 quota를 W_R 기준으로 다시 적용).
- 얇은 안: world 4개 x 칸 2개 x 렌더링 1(문서를 파일로) x 제품 2 = 16 run. D 읽기 token은 제품당 4 x (170K + 400K) = 2.28M. 문항 평가는 제품당 4 x (47 + 66) = 452. 제품의 agent loop가 파일을 여러 번 읽으면 실제 token은 이 값의 수 배가 될 수 있다(미확인).
- 이 안은 한도 소비가 커서 사용자가 승인한 뒤에만 돌린다(구독 한도). 규모 S 쪽(9.5의 36 run, 제품당 약 152K)은 작아서 별도 승인 없이 돌릴 수 있다고 제안한다.

## 13. 위험, 확인하지 못한 것, 결정이 필요한 것

### 13.1 위험과 한계

| 위험 | 영향 | 대응과 남는 한계 |
|---|---|---|
| 135M이 근거만 주어도 combine, revise 전파, induced transfer를 풀지 못함 | 135M의 헤드라인이 recall, v-bind, t-new-entities로 줄어듦 | gate(5.7)로 칸을 거른다. 줄어든 사실은 결과가 아니라 상한이다. 1.7B와 8B가 나머지를 본다 |
| 템플릿 문체가 단조로워 compaction과 agent가 실제보다 쉽거나 어렵다 | 결과를 자연어 일반으로 넓힐 수 없다 | 문서 style 3종, 중립 문장 은행, 방해 비율 보고. 외부 자료는 P5 |
| 렌더링 효과와 규칙 진술 효과가 섞임 | 문서 대 관측의 차이를 한쪽으로 해석할 수 없다 | 문구에 「묶음 효과」. dev에서 가르는 두 칸(3.6) |
| nonce 이름의 token 분해로 실제 길이가 어림보다 큼 | 분량 칸의 context 수가 줄어든다 | 보정 절차(3.5). 칸은 token으로 정의했으므로 분량 비율은 유지된다 |
| nonce 세계는 사전 지식과의 충돌을 못 잼 | KUP의 「옛 값을 더 고른다」를 이 설계로는 못 본다 | 한계로 보고. 사전 지식과 충돌하는 변형은 P5 |
| induced 조건의 규칙 귀납(F2 DERIVED 두 건)이 작은 모델에게 불가능 | F2의 combine, transfer가 135M과 일부 1.7B에서 바닥 | stated 조건과 gate |
| 이전 행렬(docs/18 §8)의 조각 100 token 가정이 틀림 | 호출 수와 token 행렬이 어긋남 | 12.3의 주의. 계획 문서가 행렬을 렌더링별로 다시 계산해야 한다 |
| 공개 저장소의 생성기와 template bank가 이후 모델의 학습 자료가 됨 | 새 모델의 점수가 부풀 수 있음 | L7: 유효 날짜와 새 cohort |
| 선택 모드의 shortcut | 선택 모드 점수가 생성 능력보다 높음 | 헤드라인은 gen. L2 점검. 선택 모드는 「판별 능력」으로만 부른다 |
| form_window와 case 판정이 설계 제안이라서 학습자의 내부 판정과 어긋남 | P1의 context switch 정확도 해석 | 표지를 「평가자의 정의」로 부르고 sensitivity(form_window 2, 3, 4)를 dev에서 보고 |
| 반사실 stream 비용 | 간섭 측정 비용 증가 | 일부 world에서만(8.4) |
| u1-near의 near-miss 이름 | 철자가 비슷하다는 이유만으로 합쳐 답하기(confab_nearest)가 쉬워짐 | 편집 거리 1과 2를 분리해 보고 |

### 13.2 확인하지 못한 것

- 135M, 360M, 1.7B 어느 것도 이 세계의 문항에서 실제 성공률을 모른다(NOT RUN). 모든 「기대」는 가설이다.
- 이 명세의 이름 문법이 만든 이름의 tokenizer 분해(수, 흔한 단어 조각)는 실행하지 않았다. 3.4의 검사는 구현자의 몫이다.
- alphaXiv 도구는 질문과 관련 높은 쪽만 발췌해 준다. 위 선례의 읽지 못한 절은 「읽지 않음」이다. TOFU(S194)와 Chang 외(S193)는 읽지 않았다.
- SmolLM2-135M-Instruct 모델 카드는 WebFetch 요약으로 읽었다. IFEval 29.9 등 수치는 요약 도구의 출력이며 원문 표를 다시 대조하지 않았다.
- Qwen3 소형 모델의 context와 tokenizer는 확인하지 않았다(다른 조사의 몫).
- 제품 agent의 실제 한도와 도구 환경은 확인하지 않았다(다른 조사의 몫). 12.4의 W_R = 200K는 가정이다.
- 문서 렌더러가 만든 문서가 compaction과 agent에게 충분히 어려운지, 그리고 gate가 얼마나 칸을 거르는지는 dev에서만 알 수 있다.

### 13.3 결정이 필요한 것 (결정 후보)

| # | 결정 | 선택지 | 추천(제안) |
|---|---|---|---|
| 1 | gate의 기준 theta_ceil과 정책(5.7) | (a) Wilson 하한 >= 0.60, 칸 단위 거름 (b) 점추정 >= 0.75 (c) gate 없이 전부 보고 | (a). 점추정 기준은 문항 수가 작으면 흔들린다. gate 없이는 135M 결과가 바닥 효과로 오해되기 쉽다 |
| 2 | family 2를 보고선 상속(F2)으로 확정하고 순서 추론을 F3 held-out으로 내릴지(D-03 (b)의 변경) | (a) F2 상속 + F3 held-out (b) 순서 추론 유지 | (a). 이유는 1절의 표 |
| 3 | 헤드라인 readout을 선택지 없는 생성(gen)으로 두고 선택 모드를 보조로 둘지 | (a) gen 헤드라인 (b) 선택 모드 헤드라인 | (a). D-65 (b)와 같이 정한다 |
| 4 | 규칙 진술 묶음(관측+induced, 문서+stated)을 기본으로 받아들일지, 네 칸 전부를 sealed에서 돌릴지(비용 2배) | (a) 묶음 + dev 전용 가르기 (b) 네 칸 | (a). 묶음 효과임을 문구에 명시 |
| 5 | held-out 구조를 F3으로 충분하다고 볼지, 설계자가 본 적 없는 F4를 hash로 예약할지 | (a) F3 (b) F3 + F4 예약 | (b). 미지의 구조에서의 form 주장이 필요하면. 비용은 거의 없다 |

기타: W를 W_config(8192)로 두고 W_eff를 함께 보고하는 것은 D-67 (a)의 읽기다. D-55(기반 크기)와 D-56(정보 원천)은 이 명세가 (a)와 (b) 렌더링의 합성 세계를 가정한다.

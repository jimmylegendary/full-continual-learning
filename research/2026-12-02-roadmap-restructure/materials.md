# 재편 조사 기록: HOPE·Sleep의 재현 재료와 시험의 선행 사례 (2026-12-02)

**상태 라벨:** 이 문서는 2026-12-02 로드맵 재편을 위한 조사 기록이다. 문헌과 공개 자료의 서술은 **LITERATURE**이고 항목마다 확인 수준을 적었다. 대부분 초록과 공개 페이지 수준이며 논문 전문을 읽거나 코드를 실행하지 않았다. 「찾지 못했다」는 「없다」가 아니다. 제안은 **PROPOSAL**이다. 외부 수치는 저자의 보고이며 이 저장소의 결과가 아니다. 색인은 [2026-12-02-roadmap-restructure.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure.md), 참고문헌의 번호는 [catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv)의 번호다.

## 0. 한눈에 보기

### 0.1 조사 범위와 한계 (한 문단)
- 방법: arXiv 초록 페이지, arXiv HTML 일부, 저자 블로그, GitHub와 Hugging Face의 공개 메타데이터·README를 열람했다. WebFetch(작은 모델이 페이지를 요약해 돌려주는 도구) 경유가 대부분이라 수치와 문장은 원문과 대조하지 않았다. 논문 전문 정독, 코드 열람·실행, 데이터 내려받기는 하지 않았다. 유료 API, 로그인, 키 파일, runcrate는 0회다. arXiv export API는 403이어서 쓰지 않았고 우회하지 않았다.
- 확인 수준 표기: 초록만 / 공개 페이지 / 본문 일부 / 2차 출처 / 미확인(§1).
- 「찾지 못했다」는 「없다」가 아니다. 검색 범위는 §7에 적었다.

### 0.2 핵심 발견

**표 0-A. 질문별 한 줄 답**

| 질문 | 답 | 확인 수준 |
|---|---|---|
| HOPE의 공식 코드와 가중치가 있는가 | 찾지 못했다. arXiv 페이지, Google Research 블로그, 검색에서 코드 링크가 없다. 커뮤니티 재현 저장소 9건이 있고(§2.3) 가장 널리 쓰이는 것은 Apache-2.0의 kmccleary3301/nested_learning이며 스스로 mechanism-level 재현이라 밝히고 paper-scale 결과 재현은 목표가 아니라고 적는다 | 공개 페이지(README) |
| Sleep(A03)의 공식 코드가 있는가 | 찾지 못했다. arXiv 페이지, Google Research 블로그(2026-10-27), 검색 모두 코드 언급이 없다. 커뮤니티 재현도 찾지 못했다 | 공개 페이지, 검색 |
| 제목이 비슷한 다른 논문 | 「Do Language Models Need Sleep? Offline Recurrence for Improved Online Inference」 arXiv 2605.26099(Lee, McLeish, Goldstein, Fanti; v1 2026-05-25, v4 2026-11-30; 댓글 NeurIPS 2026). 코드 github.com/sangyun884/llm-sleep. NeurIPS와 ICML 포스터 페이지에는 짧은 제목 「Language Models Need Sleep」으로 올라 있어 A03과 제목이 같아진다. 인용에서 저자와 arXiv 번호로 구분한다 | 초록만, 공개 페이지 |
| Sleep은 HOPE 전용인가 | 아니다. Sleep v2 Table 3에 Sleep(Transformer: 두 수준 기억)과 Sleep(Transformer + four-level)이 있다. 기본 구조는 Hope이지만 Transformer에도 적용한다 | 본문 일부(HTML, 요약기 경유) |
| HOPE를 pretrained 모델에 얹는 경로가 논문에 있는가 | 있다. HOPE 논문의 continual learning 실험은 Llama-3 backbone을 쓰고 CMS의 MLP block을 pretrained weight로 초기화한다(§7.3, 약 15B token 계속 사전학습). 언어 모델링과 long-context 실험은 처음부터 학습(760M 30B token, 1.3B 100B token). Sleep 논문은 Llama-3B·8B, Qwen3-1.7B·8B, Llama-3.2-1B backbone을 쓰나 어떻게 multi-level block으로 바꿨는지는 읽은 범위에 없다 | 본문 일부(요약기 경유) |
| pretrained에 HOPE 기제나 Sleep을 얹은 공개 구현이 있는가 | 찾지 못했다. 가장 가까운 것은 catalog의 Titan-Llama(A04, Titans식 기억을 pretrained LLM에 retrofit) | 검색, catalog |
| TR-1B와 같은 비교(그대로 다 쓰기, compaction, 검색, agent 기억)가 2025-2026에 있는가 | 두 방식씩 비교한 평가는 많다. 네 방식을 같은 과제·같은 모델에서 비교하면서 LLM 호출 수, 호출마다 context 길이, e2e 시간, 총 token, 과제 달성을 모두 재고 투입 구간과 과제 구간을 따로 보고한 것은 읽은 범위에서 찾지 못했다(§3) | 초록만 중심 |
| 방식의 순위가 일치하는가 | 일치하지 않는다. 모델·분량·과제 종류에 따라 갈린다. 짧은 이력에서는 full-context가 강하고, 파일을 도구로 뒤지는 agent가 강하다는 보고가 여럿이고, compaction은 제약을 조용히 잃는다는 보고가 여럿이다(§3.3) | 초록과 요약 |
| 비용을 token만으로 재면 되는가 | 아니라는 보고가 있다. 「token 효율이 시스템 효율은 아니다」: 작은 호출을 길게 이어 KV cache가 빗나가면 token은 적어도 wall-clock이 늘어난다(2606.04315, S172). 이것이 USER의 e2e 시간과 호출 수를 따로 재는 근거가 된다 | 본문 일부, 초록 |
| 정보 D의 외부 후보 | 분량·라이선스·누수 기준으로 14개 후보를 표로 냈다(§4). 네 과제 종류 가운데 「나중 정보가 앞 정보를 고친 경우」까지 질문 유형으로 갖춘 공개 자료는 continual-internalization/benchmark(TU 유형)와 LongMemEval(knowledge updates), StateMemBench이다. 「구조가 같은 새 사례」를 갖춘 공개 자료는 찾지 못했다(합성 생성기가 필요) | 공개 페이지, 메타데이터 |
| TR-1A의 선행 | 지식 주입 비교에서 RAG가 미세조정보다 낫다는 보고가 반복된다(Ovadia, RAG or Learning, KUP 참조선). 계속 사전학습은 간접(추론) probe에서 거의 0이라는 보고가 있다(KUP). 순차 편집은 약 1,000건에서 무너진다는 보고(Mirage). 100과제 순차 SFT에서 단일 기제의 유지가 약하다는 보고(Compose-CL)(§5) | 초록만 |

### 0.3 이 조사를 쓰는 문서
- 논문 계획(docs/19): PAPER-0의 선행 연구는 §3.2(비교 평가 표)와 §3.3(관찰)을 쓴다. 「네 방식을 같은 장부로」가 차별점이라는 주장은 「읽은 범위에서 찾지 못했다」로만 쓴다(전수 조사가 아니다).
- 무학습 단계(docs/18): arm 정의에서 agent의 도구 집합은 §3.2의 DCI-Lite(grep과 read)와 Letta의 file 도구(grep, search_files, open)가 선례다. 정보 D의 외부 후보는 §4를 가리키고 선택은 D-56으로 둔다.
- 로드맵(docs/09): P1의 「재현 수준」은 §2.6의 단계표를 후보로 쓸 수 있다. HOPE·Sleep 공식 코드 부재는 §7의 검색 범위와 함께 적는다.
- 모든 외부 수치는 저자 보고이며 이 저장소의 결과가 아니다. 모델·설정이 달라 서로 비교하지 않는다.

## 1. 확인 수준과 표기

| 수준 | 뜻 | 이 기록에서 |
|---|---|---|
| 초록만 | arXiv 초록 페이지(서지, 날짜, 초록, 댓글)를 열었다 | 대부분의 논문 |
| 공개 페이지 | 블로그, 프로젝트 페이지, GitHub README·메타데이터, Hugging Face 카드·파일 목록을 열었다 | 저장소, 데이터 |
| 본문 일부 | arXiv HTML의 일부 구간을 열었다. 요약기 경유라 표 값은 원문 대조가 필요하다 | HOPE, Sleep, 2606.04315, 2603.04814, 2604.05096, 2504.12523 |
| 2차 출처 | 검색 결과 요약이나 다른 문서의 설명 | 일부 항목에 표시 |
| 미확인 | 열지 못했거나 언급이 없었다 | 표시 |

- 날짜는 2026-12-02 기준이다. GitHub 별 수와 갱신일은 이날의 값이다.
- 「저자 보고」는 해당 논문이 낸 숫자이며 독립 재현이 아니다.
- 이 기록의 「제안」은 조사 작성자의 제안이다. PROPOSAL이며 결정이 아니다.
- 이 기록에서 쓰는 지역 번호: WRM-n(재료와 재현 수준), WRP-n(선행 사례 관찰), WRD-n(정보 D 후보). 전역 접두와 겹치지 않는다.

## 2. HOPE·Sleep 재현 재료

### 2.1 논문이 말하는 구성요소와 학습 절차

**표 2-A. HOPE (A02, arXiv 2512.24695, v1 2025-12-31, NeurIPS 2025)**

| 구성요소 | 논문의 내용(읽은 범위) | 확인 수준 | 재현에 걸리는 점 |
|---|---|---|---|
| Nested Learning | 모델을 중첩·병렬 최적화 문제의 집합으로 본다. 각 문제는 자기 context flow를 가진다 | 초록만 | 개념 틀. 구현 단위가 아님 |
| expressive optimizer | Adam, SGD momentum을 연상 기억 모듈로 해석 | 초록만 | HOPE 구현에 필수인지 불분명 |
| self-modifying sequence model | 자기 갱신 규칙을 학습하는 Titans 변형(§8.1 Deep Self-Referential Titans) | 초록과 본문 일부 | 갱신식(§8.1)의 내용은 읽지 못함. 커뮤니티 재현이 delta rule 식을 인용(Ray0907) |
| Continuum Memory System(CMS) | 갱신 빈도가 다른 MLP block의 사슬. 갱신 빈도 f = L/C(L은 context 길이, C는 chunk 크기). 주로 Transformer의 MLP block을 대체하도록 설계 | 본문 일부 | chunk 크기 값은 읽은 구간에 없음 |
| Hope | self-modifying Titans 뒤에 CMS를 붙인 module. softmax attention으로 Titans를 바꾼 Hope-Attention 변형이 있음 | 본문 일부 | |
| 규모와 학습 | 언어 모델링 760M(30B token), 1.3B(100B token), 처음부터 학습. long-context 실험은 약 50B token, 32K vocabulary | 본문 일부(요약기) | 340M 모델은 읽은 구간에 없음(미확인) |
| continual learning 실험 | Llama-3 backbone, CMS MLP block을 pretrained weight로 초기화(§7.3), 약 15B token 계속 사전학습. class-incremental(CLINC, Banking, DBpedia). 새 언어 번역(Manchu, Kalamang). Hope-1·2·3은 추가 memory level 수 | 본문 일부(요약기) | pretrained 위에 얹는 절차는 §7.3이 가장 직접적인 근거. 세부 미확인 |
| 코드 | 논문 페이지와 Google Research 블로그(2025-11-07)에 코드·가중치 언급 없음 | 공개 페이지 | |

**표 2-B. Sleep (A03, arXiv 2606.03979, v1 2026-06-02, v2 2026-07-10)**

| 단계·구성 | 논문의 내용(읽은 범위, v2 HTML) | 확인 수준 | 재현에 걸리는 점 |
|---|---|---|---|
| 판본 | v1 2026-06-02, v2 2026-07-10. 초록 페이지 댓글이 2025-09부터 OpenReview에 공개된 판본이 있다고 밝힘. 저자 블로그 2026-10-27(Behrouz, Mirrokni) | 초록만, 공개 페이지 | 이전 판본의 존재는 확인했으나 판본 간 차이는 미확인 |
| 두 단계 | (1) Memory Consolidation: Knowledge Seeding, 작은 모델의 기억을 큰 network로 옮기는 위 방향 증류(용량 확장 포함). Generalized Distillation = on-policy distillation + RL 기반 imitation learning. (2) Dreaming: RL로 합성 데이터 curriculum을 만들어 새 지식을 되풀이하고 기존 기술을 다듬음 | 초록만 | |
| 구조 | MLP block을 sparse MoE로 본다. 공고화는 느린 block에 low-rank expert(A는 d x d_low, B는 d_low x d, d_low는 d보다 훨씬 작음)를 더한다. 파라미터는 미리 할당하고 활성화 전까지 forward와 backward에서 mask | 본문 일부(요약기) | d_low 값은 읽은 구간에 없음 |
| Knowledge Seeding 절차 | 보내는 block의 기본 weight 갱신을 계산하고, 갱신 전 모델(teacher)에서 새 weight와 새 low-rank expert를 쓰는 student로 증류. student의 기본 파라미터는 고정하고 확장 파라미터만 학습. 끝나면 보내는 block의 옛 expert를 재설정. teacher가 자기 생성물로 데이터를 만들고 sleep 중 외부 데이터 접근은 제한된다고 설명 | 본문 일부(요약기) | 증류 데이터 x의 분포는 sampling from teacher 외에 상세 미확인 |
| Learning to Imitate | teacher가 dream을 만들고 prefix를 뽑아 student가 이어 쓴다. 보상은 고정 semantic 보상과 Levenshtein 기반 token 보상의 혼합(가중치 gamma), 목적식은 이 보상과 증류 항의 혼합(가중치 alpha) | 본문 일부(요약기) | |
| Dreaming 절차 | SEAL(A45) 기반. context에서 dream m개 생성, gradient 중요도 상위 k개와 무작위 b개 선택, dream마다 LoRA 사본을 미세조정, 성능이 오르면 보상 1, ReSTEM-EM 최적화. dreaming 중 router가 무작위 expert 하나를 고름 | 본문 일부(요약기) | RL 루프와 SEAL 의존. 비용 큼 |
| backbone | class-incremental: Llama-3B, Llama3-8B. 수학 추론: Qwen3-1.7B, Qwen3-8B. ARC few-shot: Llama-3.2-1B. 지식 주입은 SEAL 설정을 따름(모델 미확인) | 본문 일부(요약기) | 변환 절차(어떻게 multi-level block으로 바꿨나)가 읽은 구간에 없음 |
| 구현 세부 | 추가 용량은 차원 64 MLP block 5개, active 파라미터 수는 기반과 같다. 학습률 5e-6, 유효 batch 32, LoRA rank 64, alpha 128, GRPO 500 step, SFT와 Sleep 각 100 step(Table 5). ARC는 과제당 dream 60개 생성(45개 기각) | 본문 일부(요약기) | GPU-시간은 읽은 구간에 없음 |
| 효율 | 같은 목표 성능(AIME-24, AIME-25, HMMT-25)에서 SFT가 Sleep의 4.3배, 3.6배, 4.8배 wall-clock(Appendix B.5). 같은 step 수에서는 SFT가 약 4배 효율적이나 성능이 비교 불가라고 적음 | 본문 일부(요약기) | 저자 보고 |
| Transformer 조건 | Table 3(SQuAD 지식 주입, Single Passage와 CPT 두 열): Sleep(Transformer) 48.1와 44.3, Sleep(Transformer + four-level) 48.9와 46.2, Dreaming 제거 35.7과 36.2, 기반 모델 31.9와 31.9, SEAL 46.7과 43.2. 텍스트는 「두 수준 기억을 가진 Transformer 기반」과 「four-level 변형」으로 구분 | 본문 일부(요약기, 표 값은 원문 대조 필요) | 이 표가 Sleep이 HOPE 전용이 아니라는 근거. 이 결과가 Melete의 이득이나 HOPE 재현을 증명하지 않는다 |
| 코드 | 논문 페이지, 블로그에 언급 없음 | 공개 페이지 | |

### 2.2 공식 코드와 가중치 (WRM-1)

| 대상 | 찾은 것 | 찾지 못한 것 | 검색한 곳 |
|---|---|---|---|
| HOPE(A02) | 없음 | 저자·소속 기관의 공식 저장소와 가중치 | arXiv 초록 페이지, Google Research 블로그, GitHub 저장소 검색, 웹 검색 |
| Sleep(A03) | 없음 | 저자 저장소, 가중치, 커뮤니티 재현 | arXiv 초록 페이지, Google Research 블로그, 웹 검색 2회, GitHub 검색(속도 제한으로 일부만) |
| Titans(A01) | catalog의 lucidrains/titans-pytorch는 비공식 구현(catalog note) | | catalog |

- 이것은 2026-12-02 시점 검색 범위의 결과다. 「없다」가 아니라 「찾지 못했다」로 쓴다.
- 웹 검색 결과 중 서드파티 블로그 한 건(「Google wants language models to learn while they sleep, we built a PyTorch lab to understand why」)이 Sleep 재현 시도를 서술한다고 나왔으나 열지 못했다(미확인). 코드 유무도 모른다.

### 2.3 커뮤니티 재현표 (WRM-2)

모두 README와 GitHub 메타데이터까지만 봤다. 코드 열람, 실행, 재현 확인은 하지 않았다.

| catalog | 저장소 | 라이선스(GitHub 메타데이터) | 별 수, 시기 | 구현했다고 하는 것 | 한계로 적은 것 | 확인 수준 |
|---|---|---|---|---|---|---|
| A79 | kmccleary3301/nested_learning (PyPI nested-learning 0.2.0) | Apache-2.0 | 711, 2025-11-10 생성, 2026-02-25 마지막 갱신과 v0.2.0 | HOPE block, CMS, self-modifying Titans 갱신 규칙과 연결(mechanism-level). 갱신 규칙의 tensor 수준 불변식 단위 시험, CMS chunking, 인과성. 760M, 1.3B 설정 파일, passkey와 PG19 perplexity 평가 script, Hydra 기반 CLI | paper-scale 결과 재현이 아니라 mechanism 감사가 목표. 기본은 stop-grad online write(미분 가능한 write 경로는 실험적). 다중 GPU online update 미지원 | 공개 페이지(README) |
| A80 | smallhours19/nested-learning-hope | MIT | 2, 2026-09-04 | 주의 없는 언어 모델(self-modifying Titans와 CMS), byte 수준 30.6M 파라미터를 FineWeb-Edu 0.3B byte로 학습(저자 보고 1.721 bits/byte), needle 회수와 8K 외삽 평가 script | 공식 코드가 없어 논문과 기존 재현으로 만들었다고 적고 DEVIATIONS 문서에 이탈을 기록. Hugging Face 카드는 가중치 미게시(같은 recipe로 단일 GPU에서 재현한다고 안내) | 공개 페이지 |
| A81 | obekt/HOPE-nested-learning | 검출되지 않음(README 배지는 MIT, 최상위 목록에 LICENSE 없음) | 93, 2025-12-01 생성, 2026-11-05 갱신 | 처음부터 구현. delta rule fast memory, gated chunk-parallel scan, CMS 갱신 주기 3단(1, 4, 16 step). Mac에서 약 15시간(48k step, 약 786M token) 학습 | 저자 자신의 사전 등록 시험에서 사실 회상은 거의 0(새 사실 25개 top-5 0/25), continual learning에서 multi-frequency tier가 이 예산에서는 아무것도 보호하지 못했다고 적음(저자 보고). README의 논문 연도 표기는 부정확 | 공개 페이지 |
| A82 | Ray0907/Hope | MIT | 3, 2025-12-01 생성, 2026-01-03 갱신 | Self-Modifying Titans delta rule(논문 식 28-29를 인용), CMS(식 30-31), MIRAS 틀, Titans 변형 MAC, MAG, MAL 선택 | README 앞부분만 읽음. 한계 서술 미확인 | 공개 페이지(일부) |
| A83 | DewashishCodes/Nested-Learning | 검출되지 않음 | 7, 2025-11-28 | notebook으로 CMS, nested optimizer 5종, self-modifying MLP(rank-1과 rank-k), HOPE block, Tiny Shakespeare 예제 | README가 CMS를 Contextual Multi-Scale Memory로 적어 논문의 Continuum Memory System과 이름이 다르다. 충실도 주의 | 공개 페이지(일부) |
| A84 | aryateja2106/nested-learning | Apache-2.0(README 배지는 MIT로 서로 다름) | 13, 2025-12-07 생성, 2025-12-10 갱신 | 처음부터 구현(quickstart 학습 script, notebook, demo app이 있다고 검색 요약이 적음) | README 대부분이 작성 도구 홍보라 구현 범위는 불분명 | 2차 출처와 공개 페이지(일부) |
| A85 | PSRben/VisionHOPE | MIT | 1,377, 2026-09-27 생성, 2026-10-12 갱신 | vision backbone용(언어 모델이 아님). official이라고 적었으나 HOPE 저자와의 관계 미확인 | | 공개 페이지(메타데이터) |
| A88 | rlaope/HOPE-tensorflow | MIT | 3, 2026-05-19 생성, 2026-05-30 갱신 | TensorFlow 구현. 논문 식과 코드의 대응을 길게 설명하는 문서가 있다고 검색 요약이 적음 | README 미열람 | 2차 출처, 메타데이터 |
| - | Paper17mind/nested-learning | MIT | 0, 2026-10-09 생성 | NumPy만 쓴 구현이라고 검색 요약이 적음. README 미열람 | | 2차 출처 |

- 가장 쓸 만한 참조: kmccleary3301(라이선스, 시험, 한계 서술이 명확하고 갱신이 있었음). 단 2026-02-25 이후 갱신이 없다. 이 저장소에 코드를 복사하지 않고 읽기 참조로만 쓰는 것이 안전하다(작성자 제안). 라이선스 파일이 없는 obekt와 DewashishCodes는 코드를 가져오지 않는다.
- 부정적 결과가 있는 obekt: 작은 예산의 처음부터 학습에서 multi-frequency가 망각을 막지 못했다는 저자 보고는 HOPE 기제를 pretrained에 얹는 P1에서 같은 결과가 나올 수 있다는 경고로 읽을 수 있다. 그 결과는 처음부터 학습이고 pretrained retrofit이 아니므로 직접 근거는 아니다(작성자 해석).
- pretrained 모델에 CMS나 HOPE를 얹는 공개 구현, Sleep 구현은 찾지 못했다.

### 2.4 Sleep과 Transformer에 적용한 조건 (WRM-3)
- Sleep은 HOPE 전용이 아니다. v2 Table 3이 Transformer 조건을 따로 둔다(§2.1 표 2-B). 2026-11-22 기록이 이미 같은 정리를 했다([abc-evaluation-2026-11-22.md](/home/jimmy/repos/full-continual-learning/references/abc-evaluation-2026-11-22.md)).
- 표 2-B의 Sleep 구성(low-rank expert를 느린 block에 더하고 증류로 옮김)은 이 저장소의 D-51 추천안(i)(context별 low-rank 변화량을 schema로 저장)과 모양이 비슷하나 목적이 다르다. Sleep의 low-rank expert는 공고화 대상이고 context 키로 인출하는 store가 아니다. 이 차이를 좁히는 것이 P1의 새 일이다(작성자 해석, PROPOSAL).
- 논문이 backbone을 multi-level block으로 바꾸는 절차를 읽은 구간에서 밝히지 않았다. P1의 「HOPE 기제의 재현 수준 정하기」는 이 빈칸을 자체 정의로 채워야 한다.

### 2.5 제목이 비슷한 다른 논문 (WRM-4)

| 항목 | A03 | 다른 논문 |
|---|---|---|
| 제목 | Language Models Need Sleep: Learning to Self-Modify and Consolidate Memories | Do Language Models Need Sleep? Offline Recurrence for Improved Online Inference |
| 저자 | Behrouz, Hashemi, Javanmard, Mirrokni | Lee, McLeish, Goldstein, Fanti |
| arXiv | 2606.03979 (v1 2026-06-02, v2 2026-07-10) | 2605.26099 (v1 2026-05-25, v2 05-27, v3 06-05, v4 2026-11-30) |
| 핵심 | 공고화(Knowledge Seeding)와 Dreaming | 하이브리드 모델이 최근 context를 SSM block의 fast weight로 옮기고 KV cache를 비운 뒤 여러 번의 offline recurrent pass를 돌림 |
| 평가 | 지속 학습, 지식 주입, few-shot, long-context | 합성 과제(cellular automata, multi-hop graph)와 수학 추론 |
| 코드 | 찾지 못함 | github.com/sangyun884/llm-sleep (GitHub 메타데이터 2026-07-14 생성, 라이선스 검출 안 됨) |
| 학회 표기 | 초록 페이지 댓글은 OpenReview 선공개만 언급 | arXiv 댓글 NeurIPS 2026. NeurIPS 포스터는 긴 제목, ICML 포스터 페이지는 짧은 제목 「Language Models Need Sleep」 |

- 두 논문은 다른 접근이다. 서로의 증거로 쓰지 않는다.
- 위 확인은 arXiv 초록 페이지와 학회 포스터 페이지 두 곳이다. ICML 가상 페이지의 짧은 제목이 어느 판본을 가리키는지는 그 페이지가 Lee 등을 저자로 적은 것으로 확인했다.

### 2.6 P1의 「재현 수준」 단계표 후보 (WRM-5, PROPOSAL)

재편의 작업 뼈대는 P1에서 HOPE와 Sleep을 「어디까지 옮겼는지(재현 수준)를 적는다」고 정했다. 위 조사에서 나오는 단계를 제안한다. 이 단계는 이 저장소의 정의가 아니고 로드맵과 P1의 작성자가 고르거나 바꿀 수 있다.

| 단계 | 뜻 | 선례 | 이 조사의 근거 |
|---|---|---|---|
| WRL-0 | 구성 요소 단위 구현. CMS와 self-modifying Titans를 따로 시험(처음부터 학습한 소형 모델) | kmccleary3301, smallhours19 | README |
| WRL-1 | 논문의 pretrained 초기화 경로 구현. CMS MLP를 pretrained MLP weight로 초기화(§7.3) | HOPE 논문 §7.3(공개 구현은 찾지 못함) | 논문 본문 일부 |
| WRL-2 | Sleep의 Knowledge Seeding 구현: low-rank expert 증설과 증류 | Sleep 논문 §3.2-3.3(구현 없음) | 논문 본문 일부 |
| WRL-3 | Sleep의 Dreaming 구현: SEAL 기반 RL 루프 | Sleep 논문, SEAL(A45) | 논문 본문 일부 |

- 표기 제안: P1 결과마다 「HOPE: WRL-n, Sleep: WRL-n」처럼 쓴다. 이 이름 WRL은 이 기록의 지역 이름이다(전역 접두 L은 발견 수준이고 RL이라고 쓰면 reinforcement learning과 섞이므로 WRL로 적었다). WA가 이름을 바꿔도 된다.
- 비용 관련 관찰: Generalized Distillation이 RL 기반 imitation을 포함하고 Dreaming이 RL을 쓴다고 초록이 적는다. RL 없는 증류만의 최소형은 논문 구성에서 벗어난 변형이 된다. 이 경우 「Sleep」이 아니라 「Sleep의 증류 부분」이라고 써야 한다(작성자 해석).

## 3. TR-1B의 선행 사례: 그대로 다 쓰기, compaction, 검색, agent 기억의 비교 평가

TR-1B(docs/20 §5.2)는 같은 정보 D와 과제 Q에서 Transformer의 사용 방식(그대로 다 쓰기, compaction, agent)과 Melete를 비교한다. 아래는 2025-2026 평가 중심으로 읽은 선례다. 2024년 항목은 기준선으로 같이 적었다.

### 3.1 읽은 범위 한 줄
- 표 3-A는 arXiv 초록 페이지가 기본이고 일부(2603.04814, 2606.04315)만 HTML 일부를 열었다. 표의 「보고 결과」는 저자 보고이며 모델·설정이 달라 평가 사이에 값을 비교하지 않는다.

### 3.2 평가표

**표 3-A. 비교 평가와 벤치마크**

| catalog | 평가(발표) | 비교한 방식 | 재는 값 | 모델·분량·설정(읽은 범위) | 보고 결과(저자 보고) | 확인 수준 |
|---|---|---|---|---|---|---|
| S171 | Beyond the Context Window (2026-03) | Mem0식 사실 기억 대 long-context(prompt cache 사용) | 정확도(LLM judge 3표 다수결), 비용(쓰기 한 번과 질의당 읽기로 분리), 지연은 재지 않음 | GPT-5-mini 계열. LongMemEval 약 101.6k token, LoCoMo 약 16k, PersonaMem v2 약 23k. 비용 계산에 USD 단가(대화당 쓰기 USD 0.0435, 질의당 읽기 USD 0.0013, long-context 요청 USD 0.029)와 캐시 입력 90% 할인 가정 | long-context가 사실 회수에서 우세. 기억 방식은 30k에서 13 turn, 100k에서 10 turn, 200k와 500k에서 9 turn 뒤부터 더 쌈. 가격은 당시 단가 가정이라 이후 달라질 수 있음 | 본문 일부(요약기) |
| S172 | Cross-Scenario Generality of Agentic Memory (2026-06) | 기억 시스템 8종, agent harness(DCI-Lite: 색인 없이 grep과 read 도구로 원문을 뒤짐), 「기억 없음」 long-context 기준선 | 정확도(LLM judge), 질문당 token(구축과 질의 분리), 구축 wall-clock, 질문당 LLM 호출 수, prefill 대 decode 비율, 동시 요청 수, decode MFU | Qwen3-32B(구축, 답, judge), Qwen2.5-7B-Instruct(ALFWorld), Qwen3-4B-Instruct(부록 ablation). LoCoMo, HotpotQA, AMABench, MemoryAgentBench, ALFWorld와 MemoryArena | 색인 기반 방식은 모두 적어도 한 벤치마크에서 long-context에 뒤진다. DCI-Lite가 일반성 순위가 가장 좋음. 「token 효율이 시스템 효율은 아니다」: 작은 호출을 길게 이어 KV cache가 빗나가면 token이 적어도 wall-clock과 GPU 점유가 늘어남 | 본문 일부(요약기) |
| S173 | LongMemEval-V2 (2026-05) | RAG 계열(AgentRunbook-R) 대 trajectory를 파일로 두고 coding agent가 증거를 모으는 방식(AgentRunbook-C), 최고 RAG 기준선, coding agent 기준선 | 평균 정확도, 지연 | 질문 451개, 이력 최대 500 trajectory와 115M token. 능력 5종(정적 상태, 동적 상태 추적, 작업 흐름, 환경 함정, 전제 인식) | AgentRunbook-C 72.5%, 최고 RAG 48.5%, coding agent 기준선 69.3%. coding agent 계열은 지연이 큼 | 초록만 |
| S189 | Letta 블로그(2025-08) | 파일 하나에 대화 이력, file 도구(grep, search_files, open, close)를 가진 agent | LoCoMo 정확도 | GPT-4o mini. 도구 규칙이 첫 호출을 search_files로 고정 | 74.0%. 비교한 Mem0 수치는 Mem0 자체 보고 인용이며 재현하지 못했다고 밝힘. 업체 글이고 agent가 부분 자율이다 | 공개 페이지 |
| S177 | ConvoMem (2025-11) | full-context 대 Mem0 등 기억 시스템 | 정확도, 이력 길이별 | 질문 75,336개. 이력 150 상호작용 이하 | 가장 어려운 multi-message 사례에서 full-context 70-82%, Mem0 30-45%. 첫 약 30 대화는 long-context, 150까지는 가능, 이후 hybrid나 RAG가 필요하다는 주장 | 초록만 |
| S178 | StateMemBench (2026-08) | 기억 시스템, RAG, long-context 기준선, 상태 추적 방법 StateMem | 현재 상태 정답, 폐기된 상태 답, 기타 실패를 나눠 채점 | 시나리오 234개, 길이 두 구간. DeepSeek-V4-Flash, Qwen-3.5-9B | 모든 기준선이 어려움을 겪음. 길이와 비용을 맞춘 대조로 구조 효과를 분리했다고 주장 | 초록만 |
| S174 | Benchmarks Are Surprisingly Compaction-Friendly (2026-10) | compaction 전략 5종 | 과제 성과, 요약이 떨어뜨린 제약 | OpenCode scaffold, 모델 3종, PaperBench, ProgramBench, PostTrainBench | 기본 self-summarization을 이기는 전략이 없음. 공격적으로 버리면 최대 20점 손해. ProgramBench의 첫 요약이 부정행위 금지 규칙의 약 1/3을 떨어뜨림. 목표가 고정이고 진행이 디스크에 남는 벤치마크라서 손실이 가려진다는 주장 | 초록만 |
| S175 | CompAct-Bench (2026-11) | compactor들을 같은 유지 비율에서 비교 | compaction 이후 과제 완수 정확도 | 성공한 trajectory의 25%, 50%, 75% 지점에 compaction. BrowseComp, SWE-bench, 업체 내부 과제 | 최고 모델도 공격적 compaction에서 정확도가 떨어짐. 실패는 상태 왜곡(풀리지 않은 문제를 결론으로 보는 등)과 누락 | 초록만 |
| S176 | ACON (2025-10, v3 2026-06) | 압축 지침을 실패 분석으로 다듬는 방법 대 압축 기준선 | peak token, 과제 성공 | AppWorld, OfficeBench, multi-objective QA | peak token 26-54% 감소하며 성공 개선. 압축기를 작은 모델로 증류 | 초록만 |
| S187 | CompactionBench (2026-11, Preprints.org) | 동기 compaction 대 비동기 방법 APEC | token 소비, 비용, 전경 지연, 실행 시간, prefix cache 재사용, 과제 품질 | Copilot 코딩 세션 13.5M개 분석에서 세션의 약 7.8%가 compaction을 쓰고 token의 약 44.2%를 차지 | APEC가 비용 최대 25.4%, 실행 시간 최대 9.6% 감소 | 공개 페이지 |
| S188 | Parallel Context Compaction (2026-05) | 순차 대 병렬 compaction | end-to-end 시간, 처리량 | 모델 4종(8B-120B), HotpotQA, LoCoMo | 같은 decode 양에서 wall time 감소 | 초록만 |
| S180 | Long Context vs. RAG (2024-12) | long-context, chunk 검색, 요약 기반 검색 | QA 정확도 | | long-context가 대체로 우세. 요약 기반 검색은 long-context 수준. chunk 검색은 뒤처짐. 대화·일반 질의에서는 RAG 우위 | 초록만 |
| S181 | RAG or Long-Context (2024-07) | RAG 대 long-context, 질의별 선택하는 Self-Route | 정확도, 계산 비용 | 모델 3종 | 자원이 충분하면 long-context 우세. RAG는 훨씬 쌈 | 초록만 |
| S179 | LoCoMo (2024-02) | long-context 모델과 RAG | QA, 사건 요약, 대화 생성 | 대화 약 300 turn, 평균 약 9K token, 최대 35 session | 둘 다 사람보다 크게 낮음 | 초록만 |
| S182 | HELMET (2024-10) | long-context 모델 59종 | 7개 응용 범주 | 최대 128K token | needle-in-a-haystack 점수가 downstream을 잘 예측하지 못함 | 초록만 |
| S184 | RULER (2024-04) | long-context 모델 17종 | 13개 과제 | 합성, 길이 조절 | 32K 이상을 주장하는 모델 중 약 절반만 32K에서 만족스러운 성능 | 초록만 |
| S183 | BEAM (2025-10) | 1M token context 모델과 기억 구조 LIGHT | 질문 2,000개 | 대화 100개, 최대 10M token | 대화가 길어지면 1M context 모델도 어려움 | 초록만 |
| S190 | BABILong (2024-06) | long-context 모델, RAG, 순환 기억 transformer | 추론 과제 20종 | 분할이 최대 10M token | 모델이 context의 10-20%만 씀. RAG는 단일 사실 QA에서 길이와 무관하게 약 60% | 초록만 |
| S186 | Leto (2026-11) | 기억 시스템 6종 | 5개 벤치마크 | | 검색 요약에 LongMemEval의 full-history 대 Mem0 수치가 보였으나 표를 직접 확인하지 못함(2차 출처). S171 평가와 방향이 다르면 모델·설정 차이일 수 있음 | 초록만, 2차 출처 |

catalog에 이미 있는 선례(다시 넣지 않았다): S29 LongMemEval(질문 500개, 정보 추출·multi-session 추론·시간 추론·knowledge updates·기권의 다섯 능력), S30 MemoryAgentBench(정확한 회수, test-time learning, long-range 이해, selective forgetting의 네 능력, context 기반·RAG·외부 기억 agent 비교), S74 Mem0(LoCoMo에서 full-context 대비 p95 지연 91% 감소와 token 90% 이상 절감을 저자가 보고), S75 MemGPT, S118 기억 survey, A61 Sleep-time Compute.

### 3.3 USER의 다섯 값과 읽은 평가가 재는 값

「읽은 범위의 판정」이다. 논문 다른 곳에 보고했을 수 있다.

| 값(USER, docs/20 §5.2) | S171 | S172 | S173 | S187(CompactionBench) | 비고 |
|---|---|---|---|---|---|
| LLM 호출 수 | 미확인 | 있음(질문당) | 미확인 | 미확인 | S172만 확인 |
| 호출마다 context 길이 | 분량 평균만 | 호출별 길이는 미확인(prefill 대 decode 비율은 있음) | 미확인 | prefix cache 재사용은 있음 | 호출별 분포를 보고한 평가는 읽은 범위에 없음 |
| e2e 시간 | 없음 | 구축 wall-clock은 있음, 질의 지연은 미확인 | 지연 있음 | 전경 지연과 실행 시간 있음 | 투입 구간과 과제 구간을 나눠 보고한 평가는 읽은 범위에 없음 |
| 총 token | 비용 계산용 | 있음(구축과 질의 분리) | 미확인 | 있음 | |
| 과제 달성 | 있음 | 있음 | 있음 | 있음 | |

### 3.4 관찰 (WRP)
- WRP-1 방식의 순위는 일치하지 않는다. long-context가 낫다는 보고(S171, S172, S177, S180, S181), 파일을 도구로 뒤지는 agent가 낫다는 보고(S172, S173, S189), 기억 시스템이 낫다는 보고(S74, S183의 LIGHT)가 같이 있다. 모델, 이력 길이, 과제 종류, 채점기가 달라서다. 이 저장소의 TR-1B가 분량 축(한도 안, 근처, 초과)과 과제 종류 축을 따로 두는 설계는 이 불일치를 구조적으로 드러내는 방향과 맞는다(작성자 해석).
- WRP-2 비용 축의 정의가 평가마다 다르다. token(S171), token과 호출 수와 wall-clock(S172), 전경 지연과 prefix cache(S187), 비동기 처리(S188)가 각각 다르다. S172가 token이 같아도 wall-clock이 다르다고 보였으므로 USER가 호출 수, 호출마다 context 길이, e2e 시간, 총 token을 따로 재는 것은 선례와 맞는다. 투입 구간과 과제 구간을 나눠 보고하는 것(D-53 추천안)은 읽은 범위에서 선례를 찾지 못했다. S171이 쓰기 비용과 읽기 비용을 나눈 것이 가장 가깝다.
- WRP-3 compaction은 제약을 조용히 잃는다는 보고가 반복된다(S174, S175). 이 결과는 TR-1B의 ctx-compact arm이 나중 정보가 앞 정보를 고친 경우 과제와 단순 회수 과제에서 다르게 무너질 수 있다는 가설의 근거다(PROPOSAL). 요약기와 요약 방식(재귀 요약인지, 한 번에 다시 쓰기인지)이 결과를 크게 바꿀 수 있어 arm 정의에서 고정해야 한다.
- WRP-4 「나중 정보가 앞 정보를 고친 경우」의 선례: LongMemEval의 knowledge updates(S29), MemoryAgentBench의 selective forgetting(S30, 데이터 분할 이름은 Conflict_Resolution), StateMemBench(S178, 현재 상태 대 폐기된 상태의 분리 채점), KUP(S197, 갱신된 사실 대신 옛 사실을 계속 선호), continual-internalization의 TU 유형(S195). 채점에서 「폐기된 상태로 답함」을 실패의 한 종류로 나눈 것은 S178이 가장 명확하다.
- WRP-5 분량과 한도: LoCoMo 평균 약 9K token, LongMemEval 약 100K, BEAM과 BABILong 최대 10M, ∞Bench 평균 100K 이상. 한도 초과 구간은 기반 모델의 context 한도에 따라 달라진다. 135M급과 1.7B급의 context 한도는 모델 카드로 확인해야 하며 이 조사에서는 확인하지 않았다(미확인). 한도가 작으면 LoCoMo 정도의 분량도 한도 초과 구간에 쓸 수 있다(docs/18이 판단한다).
- WRP-6 agent 도구의 모양: 색인 없이 grep과 read로 원문을 뒤지는 방식(S172), file 도구 grep, search_files, open(S189), 파일에 저장한 trajectory를 coding agent가 뒤짐(S173)이 반복 선례다. TR-1B의 agent arm이 file 읽기·쓰기·검색과 RAG 도구를 가진 loop(docs/20 §5.2)라는 정의와 맞는다. 이 선례들의 모델은 GPT-4o mini, GPT-5-mini, Qwen3-32B 급이며 1.7B급 이하에서 같은 agent가 되는지를 보고한 선례는 읽은 범위에서 찾지 못했다(미확인). 해당 없음으로 처리하려면 모델 크기별 tool-use 능력을 무학습 단계 문서(docs/18)에서 따로 확인해야 한다.
- WRP-7 읽은 범위에서 찾지 못한 것: (a) 네 방식(그대로 다 쓰기, compaction, 검색, agent)을 같은 과제·같은 모델·같은 장부에서 비교, (b) 호출 수, 호출마다 context 길이, e2e 시간, 총 token, 과제 달성을 모두 보고, (c) 투입 구간과 과제 구간을 나눠 보고, (d) 작은 모델(1.7B 이하)과 큰 모델의 같은 기반 층 비교. 전수 조사가 아니므로 「없다」가 아니라 「읽은 범위에서 찾지 못했다」다.

### 3.5 쓸 수 있는 공개 자료(내려받지 않았다)

**표 3-B. 공개 메타데이터로만 확인**

| 자료 | 위치 | 라이선스(카드 태그) | 크기(파일 목록 메타데이터) | 내용 | 확인 수준 |
|---|---|---|---|---|---|
| MemoryAgentBench | Hugging Face ai-hyz/MemoryAgentBench | MIT | 분할 4개(Accurate_Retrieval 22, Test_Time_Learning 6, Long_Range_Understanding 110, Conflict_Resolution 8 예제), 다운로드 약 75MB, 데이터 약 132MB, 2026-06-21 갱신 | 긴 context를 다중 turn으로 바꾼 평가. 원본 자료의 출처별 누수는 미확인 | 공개 페이지(카드) |
| LongMemEval cleaned | Hugging Face xiaowu0162/longmemeval-cleaned | MIT | oracle 약 15MB, S 약 277MB, M 약 2.7GB(json 파일 크기) | 사용자와 assistant의 대화 이력에 질문 500개 | 공개 페이지(카드) |
| 실행 틀 | 논문들이 코드 링크를 거의 적지 않았다. ACON(github.com/microsoft/acon), RULER(github.com/hsiehjackson/RULER), EMem(공개 예정이라고 초록에 적음), Chronos(github.com/hbing-l/chronos) 정도다 | 미확인 | | | 초록 페이지 |
- DCI-Lite와 S172의 평가 코드는 읽은 범위에서 링크를 찾지 못했다(미확인).

## 4. 「정해진 분량의 정보 D」의 외부 후보 (D-56의 재료)

범위: 「정해진 분량의 정보」의 외부 후보 조사. 선택은 하지 않는다(선택 기준표와 선택지는 무학습 단계 문서 docs/18 §3·§12가 D-56으로 낸다). 후보마다 분량, 라이선스, 누수 위험, 과제 생성 가능성을 적었다. 내려받지 않았고 메타데이터와 페이지로만 확인했다.

### 4.1 후보표

**표 4-A. 후보 14개 (WRD-n)**

| WRD | 후보 | 분량(확인한 범위) | 라이선스 | 누수 위험 | 과제를 만들 수 있는가 | 확인 수준 |
|---|---|---|---|---|---|---|
| 1 | FictionalQA (S192) | 지어낸 사건 100개, 웹글 형태 문서 1,500편(본문 약 5.5MB), QA 7,500개 | MIT(카드 태그) | 문서가 기계 생성이고 지어낸 사건이라 pretrain 지식과의 충돌은 적을 것. 2025-06 공개라 이후에 학습된 모델에는 노출됐을 수 있음(마감 확인 필요) | 문서마다 QA가 딸려 있음(단순 회수). 결합과 고침은 따로 만들어야 함 | 공개 페이지(카드 메타데이터), 초록만 |
| 2 | KAIST 지어낸 지식(fictional-knowledge, S193) | 1K 미만 항목(카드 태그). 130개라는 수는 검색 결과 요약이라 2차 출처 | CC BY 4.0(카드 태그) | 2024-10 공개. 사전학습 중 사실 습득 연구용이라 문서가 짧고 분량이 작을 것(미확인) | probe가 딸림(내용 미확인). 한도 초과 분량은 못 됨 | 공개 페이지(카드), 2차 출처 |
| 3 | TOFU (S194) | 가상 저자 200명 x QA 20개(초록) | MIT(카드 태그) | 가상 인물이라 지식 충돌은 적으나 2024-01 공개 | 단순 회수. 분량이 작음. unlearning용 분할(forget, retain)이 있어 삭제 후 재평가 시나리오에 쓸 수 있음(작성자 제안) | 초록만, 메타데이터 |
| 4 | continual-internalization/benchmark (S195) | 평가 질문 3,518개, 훈련 문서 904행, 다운로드 약 7.66MB. world-news 868문항, code-changelogs 758문항, personalization 1,892문항 | MIT(카드 태그). world-news의 기사 원문 저작권은 미확인 | world-news는 2026-02~03 기사로 그 이전에 학습이 끝난 모델에는 새 정보. code-changelogs는 새 API. 마감 확인 필요 | 질문 유형 6종: 직접 습득(DA), 시간 갱신(TU), 바꿔 말하기(RR), 결합 multi-hop(CR), 색인(IR), 기권(BA). 4가지 과제 종류 중 세 종류에 대응(§4.2) | 공개 페이지(카드) |
| 5 | MemoryAgentBench (S30, Hugging Face) | 분할 4개, 예제 146개(22 + 6 + 110 + 8), 다운로드 약 75MB | MIT(카드 태그) | 기존 long-context 자료를 변환한 것이 많아 원 출처의 누수는 미확인 | 정확한 회수, test-time learning, long-range 이해, selective forgetting 네 능력에 질문이 있음. 고침 과제는 Conflict_Resolution 분할 8예제 | 공개 페이지(카드), 초록만 |
| 6 | LongMemEval cleaned (S29, Hugging Face) | 질문 500개. 이력 크기는 S 약 277MB, M 약 2.7GB(json 파일 크기), oracle 약 15MB | MIT(카드 태그) | 합성 대화 이력이라 대화 내용은 pretrain과 겹칠 가능성 낮으나 2024-10 공개 | 능력 5종: 정보 추출, multi-session 추론, 시간 추론, knowledge updates, 기권. 이력 길이를 늘리는 설계. 문서 묶음이 아닌 대화 형식 | 공개 페이지(카드), 초록만 |
| 7 | BABILong (S190) | 분할 길이 0k부터 10M까지 파일(Hugging Face 목록), 과제 20종 | 카드에 라이선스 태그 없음(미확인) | 사실 문장이 인물·장소에 관한 합성이라 지식 충돌은 적음. 초록 페이지에는 배경 텍스트의 출처가 없음(미확인) | 사실 연결 등 추론 과제가 있어 결합 과제에 쓸 수 있음. 고침 과제는 확인하지 못함 | 초록만, 메타데이터 |
| 8 | ConvoMem (S177) | 질문 75,336개 | CC BY-NC 4.0(카드 태그, 비상업) | 합성 대화 | 대화 형식. 비상업 라이선스라 공개 저장소에 파생물을 두는 데 제약이 될 수 있음(작성자 판단) | 초록만, 메타데이터 |
| 9 | LoCoMo (S179) | 대화 10개, 약 300 turn, 평균 약 9K token(초록) | 미확인 | 2024-02 공개, 이후 모델에 노출 가능 | QA와 사건 요약. 한도가 작은 기반에서는 한도 초과 구간에 쓸 수 있음(한도 미확인) | 초록만 |
| 10 | Wikipedia와 Wikidata의 시간 변경분(TemporalWiki, WikiBigEdit, AntiLeakBench의 생성 틀: S201, S203, S199) | 크기 미확인(큼). 내려받지 않음 | Wikipedia 본문은 CC BY-SA 4.0과 GFDL(Wikipedia 재사용 안내 페이지 확인). 저작자 표시와 동일 조건 배포가 필요 | 모델 마감 이후의 변경분만 쓰면 낮음. 마감 확인이 전제 | 사실 변경이 자연스럽게 나오므로 「나중 정보가 앞 정보를 고친 경우」를 만들기 좋음. QA를 만들려면 생성 파이프라인(LLM 사용 비용)이 필요 | 초록만, 공개 페이지(라이선스) |
| 11 | Wikinews | 분량 미확인(활동 수준은 그 페이지에서 확인하지 못함). 기사 단위로 짧음 | CC BY 4.0(2024-12-16 이후 글), CC BY 2.5(2005-09-25~2024-12-15), 이전은 공개 영역 | 마감 이후 기사는 낮음 | 질문을 사람이나 LLM이 새로 만들어야 함 | 공개 페이지(라이선스) |
| 12 | SCP Foundation wiki(지어낸 세계 문서) | 문서 수 대량(미확인) | CC BY-SA 3.0. 파생물도 CC BY-SA 3.0이어야 하고 저자 표시 필요. 이미지 하나는 예외. 데이터셋·AI 학습 사용은 안내 페이지가 다루지 않음 | 널리 수집된 공개 웹 자료라 pretrain에 들어갔을 가능성이 높다고 보이나 확인하지 못함(미확인). 지어낸 세계라 사실 충돌은 적지만 문체·설정 노출은 있을 수 있음 | 질문을 새로 만들어야 함. share-alike 조건이 공개 저장소 배포에 영향 | 공개 페이지(라이선스) |
| 13 | KUP와 RAG or Learning의 자료(S197, S196) | KUP 증거 말뭉치 약 3.3M token, 개체 1,000개, 질문 6,260개(저자 보고). RAG or Learning은 시간 표시 지식 4중쌍 513개와 그에 딸린 질문 세트(역사 111, 현재 513과 218과 59, 상식 817) | 미확인 | 두 논문 모두 마감 이후 갱신을 전제로 만듦 | 직접 probe와 간접(추론) probe가 있어 결합과 고침에 가까움. 데이터 공개 여부가 확인되지 않아 후보 조건부(공개가 확인되면) | 본문 일부(요약기), 초록만 |
| 14 | arXiv 등 모델 마감 이후 논문 묶음 | 대량 | 논문마다 다름. 본문을 저장소에 재배포하는 것은 피해야 한다고 본다(작성자 판단) | 마감 이후 논문은 낮음. 단 논문이 인용하는 앞선 지식은 모델이 알 수 있음 | 질문을 새로 만들어야 함. 목록과 ID와 hash만 공개하고 본문은 두지 않는 방식이 가능(PROPOSAL) | 미확인(arXiv 메타데이터의 라이선스는 확인하지 못함) |

### 4.2 과제 4종과 후보의 대응 (docs/20 §5.2의 과제 종류)

| 과제 종류 | 대응하는 공개 자료 | 비고 |
|---|---|---|
| 단순 회수 | 1, 2, 3, 4(DA), 5, 6, 9 모두 | |
| 여러 조각의 결합 | 4(CR: world-news의 2·3·4 hop, code-changelogs), 6(multi-session 추론), 7(사실 연결), MQuAKE(S204, multi-hop) | |
| 나중 정보가 앞 정보를 고친 경우 | 4(TU: world-news 131문항, personalization 1,111문항), 5(Conflict_Resolution 8예제), 6(knowledge updates), StateMemBench(S178, 공개 여부 미확인), 10(Wikipedia 변경분) | 「폐기된 상태로 답함」을 따로 채점하는 방식은 S178이 선례 |
| 구조가 같은 새 사례 | 공개 자료에서 찾지 못함 | 이 저장소의 합성 생성기(suite S-A)나 B Schema 생성기를 써야 한다. 여기서만큼은 외부 자료로 채울 수 없다 |

### 4.3 선택 기준에 줄 시사 (PROPOSAL)
- 분량: 외부 후보의 단일 자료는 대체로 작다(4번 약 7.66MB, 5번 약 75MB, 1번 본문 약 5.5MB). 큰 기반(8B급, 한도 수십 K token)의 한도 초과 구간을 외부 자료만으로 채우려면 여러 자료를 합치거나 BABILong, LongMemEval M 같은 길이 조절형을 써야 한다. 작은 기반(135M급)에서는 한도가 작을 것이라 외부 자료로도 충분할 수 있다(한도 미확인).
- 누수: 모든 후보에 대해 pretrain 노출을 완전히 배제할 수 없다. 이 저장소의 P0 `base` arm(정보 없음)이 곧 누수 점검이다. `base`가 높으면 그 과제는 정보 D 없이도 풀리는 것이다. 모델의 마감은 모델 카드로 확인하고 LLMLagBench(S198)처럼 실제 마감을 추정하는 방법을 보조로 쓸 수 있다.
- 라이선스와 공개 저장소: 본문을 저장소에 두기 어려운 후보(8번 비상업, 12번 share-alike, 14번 논문별)는 목록·ID·hash만 두는 manifest 방식이 가능하다(PROPOSAL). MIT인 후보(1, 3, 4, 5, 6)는 이 점에서 가장 자유롭다. 4번은 기사 원문 저작권이 미확인이므로 MIT 태그를 그대로 믿지 않는다.
- 과제 종류: 외부 자료는 「구조가 같은 새 사례」를 주지 못한다. 합성 세계 생성기는 TR-1B 네 번째 과제의 필수 재료다(재편의 작업 뼈대가 정한 「suite S-A 생성기를 통제된 정보 원천으로 다시 쓴다」와 맞음).
- 외부 자료와 합성 세계를 함께 쓰면 통제(합성)와 현실성(외부)이 나뉜다. 합성이 주 판정이고 외부는 참조선이라는 배치를 제안한다(PROPOSAL).

## 5. TR-1A의 선행 사례 (짧게)

TR-1A(docs/20 §5.3)는 같은 정보 D를 배포 전에 학습시켜 Transformer(전체 미세조정, low-rank 적응, replay)와 HOPE(Sleep)와 Melete를 비교한다. 추가 학습, 지식 편집, test-time 학습을 망각과 함께 비교한 평가를 읽은 만큼만 적는다. 모든 수치는 저자 보고다.

**표 5-A. 추가 학습과 지식 편집 평가**

| catalog | 평가 | 비교 | 망각·간섭 | 보고 결과 | 확인 수준 |
|---|---|---|---|---|---|
| S207 | Fine-Tuning or Retrieval? (2023-12) | 비지도 미세조정 대 RAG, 지식 주입 | 새 지식과 이미 본 지식 | RAG가 일관되게 낫고 미세조정은 새 사실 학습에 어려움. 같은 사실의 다양한 표현으로 학습하면 도움이 될 수 있음 | 초록만 |
| S208 | Does Fine-Tuning LLMs on New Knowledge Encourage Hallucinations? (2024-05, EMNLP 2024) | 새 지식 포함 예제로 미세조정 | 환각 경향 증가 | 새 지식 예제는 느리게 학습되고 일단 학습되면 환각이 선형으로 늘어남 | 초록만 |
| A86 | Synthetic continued pretraining (2024-09) | 작은 말뭉치에서 합성 말뭉치(EntiGraph)를 만들어 계속 사전학습 | | 원문 없이 질문에 답하고 RAG와 결합됨 | 초록만 |
| S197 | KUP (2025-04) | 계속 사전학습(CPT), rephrase, 기억 조건 학습(MCT), RAG를 참조 상한으로 | 옛 사실 선호 | CPT 계열은 간접(추론) probe에서 2% 미만. 옛 사실을 계속 내는 비율이 높음. RAG에 정답 passage를 줘도 옛 사실을 따르는 응답이 약 25%(요약기 경유) | 본문 일부, 초록만 |
| S196 | RAG or Learning? (2026-04) | 직접 생성, 지식 편집(ROME, MEMIT, WISE), LoRA 미세조정, RAG, 시간 인식 검색 Chronos | catastrophic forgetting과 시간 비일관성을 지적 | Chronos 73.86(GPT-4o), 63.64(LLaMA-3.1-8B), 최고 일반 RAG 48.56, LoRA 32.17, 직접 생성 30.34(GPT-4o). 요약기 출력이라 LoRA 수치의 모델 표기는 확인하지 못함. 전체 지속 미세조정은 시험하지 않음 | 본문 일부(요약기) |
| S203 | WikiBigEdit (2025-03, ICML 2025) | 지식 편집 방법 대 RAG 대 지속 미세조정 | 대규모 편집 | 질문 50만 개 이상. 실제 Wikidata 변경 기반 | 초록만 |
| S209 | The Mirage of Model Editing (2025-02, ACL 2025) | 순차 편집 | 일반 성능 저하는 초록에 언급 없음 | 평가 방식(teacher forcing 등)이 과대평가를 만들었고 순차 편집 약 1,000건에서 급격히 실패 | 초록만 |
| A87 | MEMIT (2022-10) | 대량 지식 편집 | | GPT-J와 GPT-NeoX에서 수천 건 편집 | 초록만 |
| S204 | MQuAKE (2023-05, EMNLP 2023) | 편집된 사실에 의존하는 multi-hop 질문 | 편집 사실의 파급 | 편집 방법은 편집한 사실 회수는 잘하나 multi-hop에서 약함. 외부에 사실을 저장하는 MeLLo 제안 | 초록만 |
| S205 | CodeUpdateArena (2024-07) | 합성 API 갱신 54개, 예제 670개 | | 갱신 문서를 앞에 붙이는 것만으로는 오픈소스 code LLM에 큰 도움이 안 됨 | 초록만 |
| S201 | TemporalWiki (2022-04, EMNLP 2022) | Wikipedia 판 사이 변경분만 학습 대 전체 학습 | 옛 지식 유지와 새 지식 습득을 같이 평가 | 변경분 학습이 전체 학습과 비슷한 perplexity를 약 1/12 계산으로 낸다고 보고 | 초록만 |
| S200 | StreamingQA (2022-05) | 새 기사를 읽으며 분기마다 평가. 매개변수 갱신 대 검색 공간에 기사 추가 | 갱신 중 망각 | 검색 방식이 빠르게 적응. 낡은 언어 모델을 쓰면 재학습한 것보다 뒤처짐 | 초록만 |
| S206 | Compose-CL (2026-09) | 순차 SFT 100과제에서 data, function, weight anchor와 병합 LoRA | 평균 최종 유지율 | 단일 기제는 유지가 약하고 조합이 1.2%에서 34.9%로 올림 | 초록만 |
| (catalog) | A47, A46, A20, A30, A59, A42, A45, A44, A62, A63, A26, A27 | LoRA 망각 비교, orthogonal LoRA, 편집(WISE, GRACE), sparse memory finetuning, SEAL, test-time training, replay | | 이미 catalog에 있다. 다시 넣지 않았다 | catalog |

### 5.1 관찰 (WRP)
- WRP-8 추가 학습과 검색을 같은 평가에서 비교한 연구(S207, S196, S197, S201, S200)는 대체로 검색을 쓰는 쪽이 낫거나 비슷하다고 보고한다. 학습 방식이 간접(추론) probe에서 무너진다는 보고(S197)와 옛 사실을 계속 낸다는 보고도 있다. 이 결과는 TR-1A에서 Transformer의 추가 학습 기준선을 약하게 잡았다는 비판을 피하려면 같은 정보 D를 가진 TR-1B의 검색·agent 방식을 같은 장부로 옆에 두어야 한다는 방향을 준다(작성자 해석, PROPOSAL).
- WRP-9 TR-1A 비교 설계에서 반복된 약점: 유지율을 한 과제 묶음의 평균으로 보고하는 것, 편집 평가에서 teacher forcing 같은 평가 편향(S209), 학습 비용을 같이 보고하지 않는 것. 이 저장소의 장부 계약(2026-11-22 기록 §3)이 막으려는 문제와 같다.
- 읽은 범위에서 HOPE, Titans류 test-time 기억을 같은 평가에서 LoRA, replay와 비교한 외부 선례는 찾지 못했다(catalog의 A44 test-time training, A45 SEAL, A42 sparse memory finetuning이 가장 가깝다). 부정적 결과 한 건은 obekt 저장소의 저자 보고(§2.3)다.

## 6. 다른 문서와의 연결 (PROPOSAL)

| 대상 | 이 조사에서 쓸 곳 | 쓰는 방법 |
|---|---|---|
| docs/09 §5 P1 | HOPE·Sleep 재현 수준 | §2.6의 단계 WRL-0~3. 공식 코드 부재는 §2.2와 §7의 검색 범위와 함께 적는다. 커뮤니티 재현은 참조하되 코드 복사는 하지 않는 것이 안전하다(§2.3 라이선스) |
| docs/09 §10 결정 표 | D-56(정보 D), D-55(기반 크기) | §4의 14개 후보와 선택 시사. D-55의 근거로는 §3.4 WRP-6(agent 선례의 모델 크기가 1.7B보다 큼) |
| docs/18 §3, §4, §6 | 시험 재료, arm 정의, 모델 두 층 | 정보 D 후보(§4), 과제 4종 대응(§4.2), arm의 도구 모양(§3.4 WRP-6), 호출·시간 장부(§3.3 표), 누수 점검으로서의 `base` arm(§4.3) |
| docs/19 PAPER-0, PAPER-1 | 선행 연구와 차별점 | §3.2 표 3-A, §3.4 WRP-1~7, §5 표 5-A. 차별점은 「네 방식을 같은 장부로 재고 투입 구간과 과제 구간을 나눠 보고」이며 「읽은 범위에서 찾지 못했다」로만 쓴다 |
| docs/15 | 비용 단가 | 이 조사의 USD 값(대화당 쓰기 USD 0.0435 등)은 2603.04814의 보고이며 이 저장소의 비용 추정이 아니다. 쓰지 않는다 |
| catalog | 새 참고문헌 | 52행(S171~S209, A76~A88). 이미 catalog에 있는 것은 넣지 않았다 |

## 7. 확인하지 못한 것, 검색 범위, 비용 행동

### 7.1 확인하지 못한 것 (미확인 목록)

| 번호 | 항목 | 이유 |
|---|---|---|
| 1 | HOPE 본문의 갱신식(§8.1), CMS의 chunk 크기, 340M 모델 여부, §7.3의 초기화 세부 | 본문 일부만 읽음(0-100K자, 180K-280K자 구간 중 요약기가 답한 부분) |
| 2 | Sleep 본문의 backbone 변환 절차, d_low 값, GPU-시간, Table 1-2 값, 한계 절 | 읽은 구간에 없음. 본문 후반 약 70K자는 별도로 부분만 읽음 |
| 3 | Sleep 판본(OpenReview 2025-09판)과 v1, v2의 차이 | 비교하지 않음 |
| 4 | 커뮤니티 저장소의 코드 품질, 실제로 되는지, 논문 결과와의 일치 | README 수준 |
| 5 | 서드파티 블로그 「Google wants language models to learn while they sleep ...」의 코드 유무 | 페이지를 열지 못함 |
| 6 | 후보 모델의 지식 마감, context 한도, tool-use 능력(135M급, 1.7B급, 8B급) | 이 조사 범위 밖(무학습 단계 문서의 몫), 확인하지 않음 |
| 7 | LoCoMo, BABILong, ∞Bench의 데이터 라이선스, MemoryAgentBench와 LongMemEval 원 출처별 누수 | 카드 태그 없음 또는 원 출처 미조사 |
| 8 | continual-internalization의 world-news 기사 원문 저작권, 연결된 논문 | 카드에 없음 |
| 9 | StateMemBench, KUP, RAG or Learning의 데이터 공개 여부 | 페이지에서 링크를 찾지 못함 |
| 10 | Leto의 LongMemEval full-history 대 Mem0 수치 | 검색 요약에서만 봄. 표를 직접 확인하지 못함 |
| 11 | 2603.04814, 2606.04315, 2604.05096, 2504.12523의 세부 수치 | 요약기 경유. 원문 대조 안 함 |
| 12 | Wikinews의 활동량, Wikipedia 변경분의 실제 크기, arXiv 메타데이터의 라이선스 | 해당 페이지에 없거나 열지 못함(Kaggle 페이지는 라이선스를 보여주지 않음) |
| 13 | SCP wiki 문서가 모델 학습에 쓰였는지 | 확인 수단 없음 |

### 7.2 검색한 곳 (「찾지 못했다」의 근거 범위)
- 웹 검색: HOPE 공개 구현, Sleep 코드, 제목이 비슷한 논문, 비교 평가(long-context 대 RAG 대 요약 대 agent 기억), compaction 평가, 마감 이후 지식 벤치마크 등 약 10회.
- arXiv 초록 페이지와 HTML 일부를 수십 개 열었다. GitHub 저장소 검색 API(비로그인)는 속도 제한으로 일부 질의만 응답했다(Sleep 관련 저장소 검색 일부는 실패). arXiv export API는 접근 거부(403)여서 쓰지 않았고 우회하지 않았다.
- Hugging Face 공개 메타데이터와 README: 카드, 파일 목록 크기만 열람(데이터 내려받기 없음).
- 저장소의 catalog.tsv, 2026-11-22 기록, abc-evaluation-2026-11-22.md, 2026-11-23-sbl-sleep-sources.md, docs/20 §5-§6을 읽었다.

### 7.3 비용 행동 (0회 확인)
- runcrate API 호출 0, 키 파일 열람 0, 로그인 0, 유료 API 호출 0, 큰 모델·말뭉치·데이터 다운로드 0, GPU 사용 0, 인스턴스 0.
- 한 일은 공개 웹 페이지와 공개 API(GitHub, Hugging Face의 메타데이터)의 GET 요청뿐이다. 저장소(worktree 포함)의 파일을 고치지 않았고 git 상태를 바꾸지 않았다.

## 8. 이 조사가 catalog에 더한 행의 색인

| catalog 번호 | 내용 |
|---|---|
| A76~A85, A88 | HOPE·Sleep 관련: 제목이 비슷한 논문, Google 블로그 2건, 커뮤니티 재현 저장소 |
| S171~S191 | TR-1B 선행: 비교 평가, 압축 평가, 장문맥 벤치마크 |
| S192~S202 | 정보 D 후보와 시간 지식 벤치마크 |
| S203~S209, A86~A87 | TR-1A 선행: 지식 편집, 추가 학습, 지속 학습 |
- status 분포: metadata-checked 39행(arXiv 초록 페이지 확인), official-search-checked 13행(블로그, GitHub, Hugging Face 확인). needs-resolution과 fulltext-read는 없다.
- 이미 catalog에 있어 다시 넣지 않은 것: A02, A03, A01, A04, A45, A47, S29, S30, S74, S75 등. 표 3-A와 5-A에서 번호로만 가리켰다.

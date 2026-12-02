# 조사 기록: HOPE, Titans, Sleep, Titan-Llama 원문 정독 (2026-12-03)

**상태 라벨:** 이 기록은 2026-12-03의 조사 기록이다. 문헌에서 옮긴 것은 **LITERATURE**(확인 수준을 항목마다 적었다), 설계 제안은 **PROPOSAL**, 수치 어림은 **ESTIMATE**다. 구현, 학습, 실험은 없다(**NOT RUN**). 계획 문서 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)와 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)가 이 기록의 절을 번호로 가리킨다. 색인은 [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md)에 있다.

작성: 2026-12-03. 상태: 조사 기록. B7, B8과 [제안] 표시 항목은 제안(PROPOSAL)이다. 구현·학습·실험은 NOT RUN이다.

## 한눈에 보기

1. 읽은 것: HOPE(arXiv 2512.24695 v1), Titans(2501.00663 v1), Sleep(2606.03979 v1·v2), Titan-Llama(2610.19210 v1)의 본문 전체. 요약 도구 답에 기대지 않고 arXiv HTML 변환본(수식은 LaTeX 원문)과 PDF 그림을 직접 읽었다. 코드 3곳(Titan-Llama 공개 코드, lucidrains, kmccleary3301)은 구조와 핵심 파일을 읽기만 했다.
2. 식은 충분하다. Titans Eq 8–18, HOPE Eq 70–97, Sleep Eq 1–5와 KS 목적식(번호 없음)이 전부 원문에 있다. 그러나 HOPE와 Sleep은 실험 초매개변수 표가 거의 없다(HOPE 없음, Sleep은 수학 추론용 Table 5뿐). 그래서 P1의 HOPE(Sleep)은 「재현」이 아니라 「재구성」이다.
3. pretrained 위에 얹은 HOPE 실험은 Hope-Attention(attention 유지 + CMS) 하나다. 자기 수정 Titans는 처음부터 학습한 실험에만 있다. 「pretrained + 자기 수정 + CMS + Sleep」은 어느 논문도 하지 않은 조합이다(B3).
4. pretrained에 신경 기억을 얹은 공개 레시피는 Titan-Llama 하나다. 저장소가 예전에 pin한 commit c60b4efa…는 존재하고 지금 main의 HEAD와 같다. NMM 3층·hidden 64, 변환 층 0–3, 학습 token 1B+0.42B+0.12B, 학습 파라미터 17.23M을 설정 파일과 코드 합산으로 확인했다(B5).
5. 가장 큰 위험: Titan-Llama 부록 C.1(Table 4)은 NMM이 유일한 장거리 경로일 때 RULER single needle이 최대 4.7%라고 보고한다. 주 설정(Table 2)의 높은 값은 뒤 12개 층이 full attention을 유지하는 설정에서 나온 것이다. P1을 「기억만이 유일한 경로」로 설계하면 회수 성능이 낮을 위험이 크다(B5-7).
6. Sleep v1→v2는 표 값이 같고(49행 일치) §3.3의 절차 서술, 저자 1명, 기여 항목 1개만 바뀌었다. v2 Table 3은 SQuAD 지식 주입(n=1, n=200)에서 Dreaming과 2수준·4수준 구성을 비교하며, 「Sleep은 Transformer에도 적용된다」의 근거다. 단 그 표의 SEAL 행(CPT 43.2)은 SEAL 원 논문의 보고값(58.2)과 다르다(B4, B9).
7. Sleep이 Llama·Qwen을 다수준 block으로 바꾸는 절차, d_low, expert 수, router, lambda·alpha·gamma 값은 명시 없음이다. Dreaming은 SEAL(ReST^EM)에 의존하며 SEAL 한 round가 750 inner loop(7B, 2xH100 약 6시간)이다(B4, 보조 읽기).
8. HOPE 논문은 두 판본이 있다. NeurIPS 본문판(23쪽 사본, 식 28–31, 340M 포함)과 arXiv v1(식 70–97)은 HOPE 결과 수치가 다르다(예: 760M avg 52.26 대 52.28, 1.3B 57.23 대 58.04). 인용에 판본을 적어야 한다(B9).
9. 가장 큰 불확실성: (a) 소형 기반에서 NMM·CMS가 회수 과제에 실제로 듣는가. (b) 논문이 밝히지 않은 값이 많아 결과를 논문과 직접 비교할 수 없다.
10. 계획 문서가 가져갈 것: B7 재현 수준표(구성요소 5개 x 0~3), B8 소형 기반 적용안(층당 추가 파라미터 식과 SmolLM2 값), B9 불일치 목록, B5·B6의 읽기 참조 파일 목록, 「확인하지 못한 것」과 「결정이 필요한 것」(맨 끝).

## 0. 읽은 범위와 확인 수준

확인 수준 용어: 본문 전체 / 본문 일부(절) / 초록만 / 공개 페이지 / 코드 열람(경로) / 2차 출처 / 미확인. 「그림 판독」은 PDF 그림을 눈으로 읽은 근사값이다.

| 대상 | 판본·pin | 읽은 방법 | 확인 수준 |
|---|---|---|---|
| HOPE (A02) | arXiv v1 2025-12-31(판본 1개). NeurIPS 2025 표기 | arXiv HTML(LaTeX 수식 보존) 초록\~§10과 부록 A\~C 전부. PDF 33\~35쪽 그림 6\~9, 30쪽 그림 5 판독 | 본문 전체. 그림 값은 그림 판독 |
| HOPE NeurIPS 본문판 | kmccleary3301 저장소 google_papers/Nested_Learning.pdf, 23쪽, PDF 수정일 2025-10-24 | pdftotext로 §2~§4 Table 1 | 본문 일부(Table 1, 식 28–31). 부록 G는 이 사본에 없음 |
| Titans (A01) | arXiv v1 2024-12-31(판본 1개) | arXiv HTML 초록~부록 C 전부 | 본문 전체 |
| Sleep (A03) | v1 2026-06-02, v2 2026-07-10. v3는 없음(404) | v1·v2 HTML 전부, v2 PDF 2·7·10·11·12·22쪽, v1-v2 줄 단위 diff | 본문 전체. 표 49행 v1=v2 |
| Titan-Llama (A04) | arXiv v1 2026-10-13(판본 1개) | arXiv HTML 초록~부록 C 전부, PDF 2·5쪽 그림 | 본문 전체 |
| Titan-Llama 코드 | github.com/sarahpannn/titans-pytorch, main=titan-llama-core=c60b4efaa3a3c6df4deebd57cbccf75947b87cad (2026-10-08 「Add Titan-Llama support」), MIT | git clone 후 파일 읽기. 실행 0회 | 코드 열람: titan_llama.py, titans_pytorch/neural_memory.py·memory_models.py·mac_transformer.py, train_titan_llama.py, scripts/pretrain.py, configs/\*/training_config.json, fp32_adamw.py |
| lucidrains/titans-pytorch | HEAD 35a549f 2026-11-04, MIT, 「Unofficial」 | README, 파일 목록, 생성자 기본값 | 코드 열람(구조만) |
| kmccleary3301/nested_learning (A79) | HEAD 56463f3 2026-02-25, 38 commit, Apache-2.0 | README, docs/PAPER_COMPLIANCE.md, IMPLEMENTATION_STATUS.md, cms.py, levels.py, fast_state.py, titan/self_modifying.py(1\~215, 411\~632줄), configs/pilot\*.yaml | 코드 열람. hope/block.py(1973줄)와 training.py(1600줄)는 구조만 |
| SEAL (A45) | arXiv v2 2025-09-18 | alphaXiv answer_pdf_queries(원문 쪽 텍스트 반환, 요약 아님) 쪽 1,3,5\~8,18\~21,23 | 본문 일부(§3.2, §4, 부록 A·B) |
| MIRAS (A31) | arXiv v1 2025-04-17 | 같은 도구, 쪽 1~4,7,8,13,14,16 | 본문 일부(§2~§5.4, §6) |
| ATLAS(A39)·GKD·ReST^EM·LaCT·TTT | | 읽지 않음 | 미확인(이유: B2 끝) |
| SmolLM2·Qwen3-0.6B config | HF 공개 config.json | curl로 JSON만. 가중치 0 | 공개 페이지 |

표기: Eq n은 해당 논문의 식 번호다. 식은 ASCII로 옮겼다(M_t, alpha_t, eta_t, theta_t). [저자 보고]는 논문이 말한 것, [제안]은 이 조사의 제안이다. 「명시 없음」은 본문 전체를 읽고도 값이 없다는 뜻이다. 「찾지 못했다」는 읽지 않은 범위가 있을 때만 쓴다. 「」 안의 문장은 원문의 한국어 의역이며 글자 그대로의 인용이 아니다. 영어로 적은 짧은 구절만 원문 그대로다.

## B1. Titans의 neural memory (A01, arXiv 2501.00663 v1) — 본문 전체

### B1-1. 연상 기억의 목적 함수와 key·value·query [저자 보고]

| 항목 | 내용 | 위치 |
|---|---|---|
| 투영 | k_t = x_t W_K, v_t = x_t W_V, q_t = x_t W_Q. W_K, W_V는 d_in x d_in | Eq 11, Eq 15, §3.1 |
| 목적 | l(M_{t-1}; x_t) = &#124;&#124; M_{t-1}(k_t) - v_t &#124;&#124;\_2^2 | Eq 12 |
| 읽기 | y_t = M\*(q_t). M\*는 가중치 갱신 없는 forward | Eq 15 |
| 메모리 구조 | L_M >= 1층 MLP. L_M >= 2가 선형보다 표현력이 크다고 서술. 폭·expansion은 명시 없음 | §3.1 Memory Architecture |
| 깊이 비교 | L_M = 1,2,3,4. 깊을수록 ppl이 낮고 학습 throughput이 선형으로 느려짐 | §5.5, Fig 7, Fig 8 |

### B1-2. surprise, momentum, forgetting [저자 보고]

| 항목 | 식 | 위치 |
|---|---|---|
| 순간 surprise만 | M_t = M_{t-1} - theta_t grad l(M_{t-1}; x_t) | Eq 8 |
| momentum(과거 surprise) | M_t = M_{t-1} + S_t, S_t = eta_t S_{t-1} - theta_t grad l(M_{t-1}; x_t) | Eq 9, Eq 10 |
| forgetting | M_t = (1 - alpha_t) M_{t-1} + S_t, S_t는 Eq 14 = Eq 10과 같은 꼴 | Eq 13, Eq 14 |
| 계수의 뜻 | eta_t: surprise 감쇠, theta_t: 순간 surprise 반영량, alpha_t in [0,1]: 망각. 셋 다 x_t의 함수. 함수형(투영 모양)은 명시 없음 | §3.1 |
| alpha의 방향 | Titans는 (1 - alpha_t) M_{t-1}. HOPE Eq 88은 alpha_t를 곱한다(alpha_t = 1이면 망각 없음). MIRAS Table 1은 alpha_t M_{t-1}. Titan-Llama 논문은 (1 - alpha_c) M_{c-1} | 각 논문. B9-6 |

### B1-3. 기억을 backbone에 잇는 세 방식 [저자 보고]

| 방식 | 정의 | 식 | 논문이 보고한 차이 |
|---|---|---|---|
| MAC | 입력을 고정 크기 segment S^(t)로 나눈다. h_t = M\*\_{t-1}(q_t)로 과거를 읽고 [persistent p_1..p_Np] &#124;&#124; h_t &#124;&#124; S^(t)를 attention에 넣는다. 출력 y_t로 기억을 갱신(M_t = M_{t-1}(y_t))하고 o_t = y_t (x) M\*\_t(y_t) | Eq 21–25 | 긴 의존에서 가장 낫다. Table 5 long-context 97.95(MAC) 대 96.70(MAG) 대 96.91(MAL). Table 2 S-NIAH 16K에서 MAC 98.4/97.4/95.2(PK/N/W) |
| MAG | persistent를 앞에 붙인 x\~에 대해 SW-Attn과 기억 분기를 병렬로 두고 o = y (x) M(x\~)로 비선형 gating | Eq 26–28 | LM·상식 추론은 MAC과 비슷. Table 1 340M avg 47.54(MAG) 대 47.36(MAC) |
| MAL | 기억을 layer로 쌓는다. y = M(x~), o = SW-Attn(y) | Eq 29–31 | MAC·MAG보다 낮다. Table 1 340M 46.55, 760M 50.97 |

- segment 크기 C, N_p, 창 크기, N_l(장기 기억 token 수) 값은 명시 없음.
- 순수 기억(LMM, attention 없음)은 Table 1에서 340M 46.17, 400M 47.83, 760M 51.56이고 Transformer++는 42.92, 45.64, 48.69다(avg, 저자 보고).

### B1-4. persistent memory [저자 보고]

- 학습 가능하고 입력과 무관한 N_p >= 1개 벡터를 sequence 앞에 붙인다: x_new = [p_1 ... p_Np] || x (Eq 19).
- test time에 고정이다(§4.1 (3)(i)).
- 절제(Table 5): 없애면 ppl 27.01 -> 27.63, 상식 acc 47.83 -> 46.35, long-context 92.68 -> 92.49.

### B1-5. test time에 갱신되는 것과 고정인 것 [저자 보고, §4.1 (3)]

| 갱신 | 고정 |
|---|---|
| 장기 기억 M의 가중치(inner loop) | persistent memory, attention 가중치(in-context learner로만 작동), W_K·W_V·W_Q 등 outer 파라미터 |

- 바깥 loop(학습): 「inner loop에서 M의 가중치를, outer loop에서 구조 전체의 나머지 파라미터를 최적화한다」(§3.1 Objective). W_K, W_V는 inner 손실의 hyperparameter로 취급한다.
- M_0(기억의 초기 가중치)를 학습하는지: Titans 본문은 명시 없음. HOPE §8.1은 모든 기억의 초기 상태를 meta-learn한다고 쓴다. 코드에서는 학습 파라미터다(B5, B6).
- outer 손실이 inner 갱신을 통과해 역전파되는지(2차 미분 여부): Titans 본문은 명시 없음. Titan-Llama 코드는 설정에서 detach_inner_grads=false(통과)이고 클래스 기본은 true다(B5-5). kmccleary3301은 쓰기에 stop-grad가 기본이다(B6).

### B1-6. 병렬화(chunk 단위 갱신) [저자 보고, §3.2, Fig 1]

- chunk 크기를 b >= 1로 둔다. gradient를 chunk 시작 가중치 M_{t'}에서 계산한다: t' = t - mod(t, b).
- Eq 16: M_t = (1 - alpha_t) M_{t-1} - theta_t grad l(M_{t-1}; x_t) = beta_t M_0 - sum_{i=1..t} theta_i (beta_t / beta_i) grad l(M_{t'}; x_i), beta_i = prod_{j=1..i} (1 - alpha_j).
- Eq 17: 선형 기억의 첫 chunk에서 합이 Theta_b B_b (W_0 X - X) X^T 꼴의 matmul이 된다. 여기서 key·value가 모두 x_t로 적혀 있다(Eq 11–12와 다름, B9-5).
- Eq 18: momentum S_t = eta_t S_{t-1} - theta_t u_t, u_t = grad l(M_{t'}; x_t)는 선형 재귀라 parallel associative scan으로 푼다.
- 선택지: alpha, theta, eta를 token 함수 대신 chunk 함수로 두면 LTI라 global convolution으로 더 빠르다. 실험은 token 함수를 썼다(§3.2 끝).
- 구조 요약: chunk 사이는 비선형 재귀, chunk 안은 선형 재귀(부록 C).

### B1-7. 구조 세부와 학습 설정 [저자 보고]

| 항목 | 내용 | 위치 |
|---|---|---|
| 구성 | 모든 block에 residual. q·k·v에 SiLU. q,k는 l2 정규화. q·k·v 투영 뒤에 각각 1D depthwise-separable conv. 출력 전 linear gating | §4.4 |
| conv 커널 크기 | Titans 본문 명시 없음(MIRAS는 4, HOPE는 window 4) | |
| 크기·자료 | 170M, 340M, 400M은 FineWeb-Edu 15B token, 760M은 30B token | §5.1 |
| 학습 | Llama2 tokenizer vocab 32K, 길이 4K, AdamW lr 4e-4 cosine annealing, batch 0.5M token, weight decay 0.1 | §5.1 Training |
| 코드 | 「PyTorch와 JAX로 구현했고 곧 공개하려 한다」. 공식 코드 링크는 논문에 없음(lucidrains는 비공식) | §6 |

- 평가: Wikitext·LMB ppl과 PIQA 등 7개 상식 추론(Appendix B), S-NIAH(RULER), BABILong, 시계열(ETT·ECL·Traffic·Weather), DNA(GenomicsBenchmarks).

### B1-8. 절제(Table 5, 같은 설정, 저자 보고)

| 행 | LM ppl | 상식 acc | long-context acc |
|---|---|---|---|
| LMM | 27.01 | 47.83 | 92.68 |
| +Attn(MAC) | 26.67 | 48.65 | 97.95 |
| +Attn(MAG) | 25.70 | 48.60 | 96.70 |
| +Attn(MAL) | 25.91 | 47.87 | 96.91 |
| Linear Memory | 28.49 | 46.97 | 85.34 |
| w/o Convolution | 28.73 | 45.82 | 90.28 |
| w/o Momentum | 28.98 | 45.49 | 87.12 |
| w/o Weight Decay | 29.04 | 45.11 | 85.60 |
| w/o Persistent Memory | 27.63 | 46.35 | 92.49 |

- 저자는 기여가 weight decay, momentum, convolution, persistent memory 순이라고 쓴다(§5.9).

## B2. HOPE(Nested Learning) (A02, arXiv 2512.24695 v1) — 본문 전체

### B2-1. Continuum Memory System(CMS) [저자 보고]

| 항목 | 내용 | 위치 |
|---|---|---|
| 빈도의 정의 | 구성요소 A의 f_A = 단위 시간당 갱신 수. 단위 시간 = 한 데이터 점에 대한 갱신 한 step | Definition 2, §3.2 |
| 사슬 | y_t = MLP^(f_k)( MLP^(f_{k-1})( ... MLP^(f_1)(x_t) ) ) | Eq 70 |
| 갱신 | theta^(f_l)\_{i+1} = theta^(f_l)\_i - e_i, e_i = sum_{t=i-C^(l)}^{i} eta^(l)\_t f(theta^(f_l)\_t; x_t) (i가 C^(l)의 배수일 때), 아니면 0 | Eq 71 |
| chunk 크기 | C^(l) := max_i C^(i) / f_l | §7.1 |
| f(.)의 뜻 | optimizer의 오차 성분. 예: gradient descent이면 grad L(theta; x_t). LM이면 L은 next-token 손실 | §7.1 |
| 수준 사이 연결 변형 1: nested | level s+1의 초기 상태를 level s에서 meta-learn: theta^(f_{s+1})\_0 = argmin_Phi E_{T~C^(s)}[ l(Theta, T; Phi) ] | Eq 72 |
| 변형 2: sequential | 앞 수준 출력이 다음 수준 입력. 모든 수준의 초기 상태를 가장 낮은 빈도 수준에서 backprop으로 meta-learn | Eq 73 |
| 변형 3: independent | y_t = Agg( MLP^(f_k)(x_t), ..., MLP^(f_1)(x_t) ). Agg 예: 학습 가능한 가중합 | Eq 74 |
| Hope가 쓰는 변형 | Eq 97이 Eq 70과 같은 사슬이므로 sequential로 읽힌다. 논문이 변형을 직접 지정하지는 않는다 | [제안: 해석] |
| 수준 수·주기 값 | 실험 설정 값은 명시 없음. 그림 5는 도식(chunk length 16 / 1M / 16M, frequency 1M / 16 / 1, BPTT length L / b_1 / 1). 그림 7은 「Lowest Freq = 512, 2K, 8K」와 levels 1~4 | §9.1, Fig 5, Fig 7 |
| 비용 서술 | 갱신 시각이 된 block만 갱신한다. 4수준 Hope-Attention의 평균 갱신 비용 O( (1/f_hat) x (L_layer/5) x d_in^2 ) 파라미터. 도출 없음 | §7.1 |

- 연결: 앞 수준 출력이 뒤 수준 입력(Eq 70). 같은 gradient 흐름 안에서 서로 다른 주기로 갱신(§3.3 「Knowledge Transfer via Backpropagation」). 초기 상태는 바깥 loop에서 학습(Eq 73).
- 설계 근거 서술: 한 block이 갱신돼 지식을 잃어도 더 높은 빈도 수준에 남아 있고, 초기 상태 backprop이 낮은 빈도 쪽으로 되돌린다고 한다(§7.1). 실험 증거는 Fig 7(수준 수)과 Table 6 「w/o CMS」다.

### B2-2. 자기 수정 Titans [저자 보고, §8.1~§8.2]

| 단계 | 식 | 위치 |
|---|---|---|
| 일반 연상 기억 | k_t = x_t W_k, v_t = x_t W_v, q_t = x_t W_q, eta_t = x_t W_eta, alpha_t = x_t W_alpha. min_M L(M; k_t, v_t). y_t = M_t q_t | Eq 76–78 |
| 투영도 기억으로 | k_t = M_{k,t-1}(x_t), v_t = M_{v,t-1}(x_t), q_t = M_{q,t-1}(x_t), eta_t = M_{eta,t-1}(x_t), alpha_t = M_{alpha,t-1}(x_t) | Eq 79–82 |
| 자기 생성 값 | v^\_{box,t} = M_{box,t-1}(v_t), box in {k, v, q, eta, alpha, memory} | Eq 84, Eq 85 |
| 갱신(DGD + weight decay) | M_{box,t} = M_{box,t-1} (alpha_t I - eta_t k_t k_t^T) - eta_t grad L_{M_{box,t-1}}( M_{box,t-1}; k_t, v^\_{box,t} ) | Eq 88 (= Eq 96) |
| 목적 | L(M; k, v) = &#124;&#124; M(k) - v &#124;&#124;\_2^2 | §8.1 |
| 기억 구조 | M_box(.) = (.) + W_{box,1} sigma( W_{box,2}(.) ). 2층 MLP + residual. 폭 명시 없음 | Eq 89, Eq 91 |
| chunk 병렬 | f_box = L / C_box. 모든 원소를 chunk 시작 상태에서 만든다. chunk 크기는 M_memory용과 나머지용 두 값 | §8.2, Eq 90 |
| 선형 기억의 닫힌 형 | dot-product 목적: M_t = M_{t-1}(alpha_t I - eta_t k k^T) - eta_t v^ k^T. L2 목적: ... - eta_t (M_{chunk start} k - v^) k^T | Eq 92, Eq 93 |
| 초기 상태 | 모든 기억의 M_{box,0}은 모든 sequence에 걸쳐 meta-learn | §8.1 |

- 읽기는 갱신 전 상태를 쓴다: o_t = M_{memory,t-1}(q_t) (Eq 94).
- DGD 기본형: W_{t+1} = W_t (I - eta'\_t x_t x_t^T) - eta'\_t grad_{y} L(W_t; x_t) (x) x_t, eta'\_t = eta_t / (1 + eta_t) (Eq 57). 본문은 ||x_t||\_2 = lambda로 쓰고 eta'을 이렇게 둔다. 부록 C의 일반형은 alpha_t = 1 / (lambda^2 + eta_t)(Eq 117–121)이며, lambda = 1이고 부록의 eta가 본문 eta의 역수일 때 본문과 맞는다(B9-3).
- 읽는 사람이 주의할 점: Eq 88에 DGD의 (alpha I - eta k k^T) 항과 L2 gradient 항이 둘 다 있다. 두 항이 delta 보정을 이중으로 세는지 원문은 말하지 않는다. 구현이 갈릴 수 있다(B6의 kmccleary 구현은 w2에만 (alpha I - eta k k^T)를 곱한다).

### B2-3. Hope 블록의 조립 순서 [저자 보고, Eq 94–97, Fig 5]

1. (정규화) -> 지역 conv(window 4, 식에서는 생략). q, k는 l2 정규화(§8.3).
2. q_t = x_t W_q(고정 투영), k_t = M_k(x_t), v_t = M_v(x_t), eta_t = M_eta(x_t), alpha_t = M_alpha(x_t).
3. 읽기: o_t = M_memory,t-1(q_t).
4. 자기 생성 값 v^ = M_box,t-1(v_t)를 만들고 6개 기억을 Eq 96으로 갱신한다.
5. y_t = MLP^(f_k)( ... MLP^(f_1)(o_t) ) (Eq 97). 그림 5는 Self Modifying Titans 다음에 High, Mid, Low Frequency FFN 순이다.
- Hope-Attention은 1~4 대신 softmax global attention을 쓴다(§8.3).
- 정규화·residual의 정확한 자리는 명시 없음(식에서 생략한다고만 적음).

### B2-4. 「optimizer도 연상 기억」이 구현에 미치는 부분 [저자 보고 + 해석]

| 논문의 서술 | Hope 구현에 들어가는가 | 위치 |
|---|---|---|
| DGD(Delta Gradient Descent) | 들어간다. 자기 수정 Titans의 inner 갱신(Eq 88) | Eq 56–57, 부록 C |
| delta momentum, deep momentum GD, 고차 feature map, 비선형 출력 | 제안만. Hope 식에는 없다 | Eq 48–52 |
| Muon의 NewtonSchulz를 연상 기억으로 해석 | 해석만 | Eq 42–44 |
| M3 optimizer(Algorithm 1, Eq 75) | 쓰지 않는다. CMS를 optimizer에 적용한 proof of concept. ViT와 LM 효율 비교에만(Fig 11, 12). Muon보다 느리고 AdaMuon과 비슷 | §7.2, §9.7 |
| outer optimizer | AdamW, lr은 모델별로 맞춤(값 명시 없음), 나머지는 Titans의 기본 설정을 따른다고만 씀 | §9.2, §9.3 |
| momentum | Table 6에 「w/o Momentum」 절제가 있으나 Eq 88에는 momentum 항이 없다 | B9-3 |

- 훈련 종료 때 optimizer의 momentum 상태가 버려지고 그 상태 없이 이어 학습하면 불리하다는 서술이 있다(§4.5 끝). retrofit의 outer optimizer를 새로 시작하는 것의 의미로 읽을 수 있다 [제안: 해석].

### B2-5. 학습 절차와 규모 [저자 보고]

| 항목 | 값 | 위치 |
|---|---|---|
| 목적 | next-token prediction | §7.1 |
| 안쪽 갱신 | 자기 수정 기억 Eq 88·Eq 90, CMS Eq 71 | |
| 바깥 갱신 | AdamW. lr, batch, seq 길이 명시 없음. 「Titans의 default optimizer configuration」을 따른다 | §9.2, §9.3 |
| truncation | 그림 5의 「BPTT Length」 라벨(L, b_1, 1)만. 실제 값 명시 없음 | Fig 5 |
| 언어 모델 | 760M / 30B token, 1.3B / 100B token. FineWeb-Edu와 장문 문서의 mixture(비율 명시 없음), vocab 32K | §9.3, Table 2 |
| 장문 실험 | 약 50B token, 처음부터 학습 | §9.2 |
| pretrained 위 | Llama3-8B와 「Llama-3B」, CMS 변환 후 15B token 계속 사전학습 | §9.1 |

- 340M 모델은 arXiv v1에 없다(NeurIPS 본문판 Table 1에만 있다, B9-1).

### B2-6. 평가 과제와 저자 보고 결과(표 번호는 arXiv v1 PDF 기준, HTML 변환본과 일치 확인)

| 표 | 내용 | 값(저자 보고) |
|---|---|---|
| Table 1 | RULER NIAH 4K/8K/16K | S-NIAH-1 Hope 100/100/100, Titans 100/100/100, Transformer 88.6/76.4/79.8. S-NIAH-2 Hope 99.2/88.4/78.2, Titans 99.6/84.6/75.4. S-NIAH-3 Hope 73.2/46.2/24.8, Titans 74.2/42.8/21.2. MK-NIAH-1 Hope 29.4/24.8/14.8, Transformer 79.4/83.0/61.4. MQ Hope 31.7/24.8/14.2. MV Hope 31.4/17.2/11.4. Hope-Attention은 S-NIAH-1에서 100/100/100(Transformer 88.6/76.4/79.8)이고 S-NIAH-2는 100/98.4/94.4로 Transformer 100/98.8/94.2와 비슷하다 |
| Table 2 | LM ppl과 상식 7개 | 760M/30B: Hope Wiki 18.68, LMB 20.07, avg 52.28 / Titans 20.08, 21.52, 51.68 / Transformer++ 24.18, 24.27, 50.11. 1.3B/100B: Hope 14.39, 10.08, avg 58.04 / Titans 15.60, 11.41, 56.82 / Transformer++ 17.92, 17.73, 53.38 |
| Table 3 | in-context recall(SWDE, NQ, DROP, FDA, SQUAD, TQA) | Hope 65.9/21.2/22.8/41.9/33.0/57.7. Transformers 71.4/22.0/23.9/67.3/39.4/59.1. Titans 60.8/20.3/22.0/37.6/31.8/57.5 |
| Table 4 | MAD(Compress, ICR, Fuzzy ICR, Selective Copy, Memory) | Hope 51.2/100/52.1/99.7/85.2. Transformers 49.4/100/47.9/96.2/83.7 |
| Table 5 | 형식 언어(parity 등 12칸) | Hope 전부 100.0(LSTM·SRWM도 100) |
| Table 6 | 절제(1.3B 평균 ppl / 상식 acc) | Hope 12.24 / 58.1. w/o DGD 13.41 / 56.5. w/o Momentum 13.58 / 56.9. w/o weight decay 13.71 / 57.2. w/o CMS 13.04 / 57.3. w/o inner-projection k 13.77 / 56.9, v 13.90 / 55.1, q 12.19 / 57.4 |
| Fig 6 | class-incremental(CLINC, Banking, DBpedia), Llama-3B와 Llama3-8B | 막대, 값 라벨 없음. 그림 판독 근사: CLINC 3B In-Context 58, EWC 61, InCA 65, Hope 69. CLINC 8B 78, 80, 88, 93. DBpedia 8B 70, 71, 78, 82 |
| Fig 7 | 수준 수 1~4, Lowest Freq 512/2K/8K | 그림 판독 근사: MK-NIAH 512는 약 90 -> 100(4수준), ICL 약 89, DuoAttention 약 47. LongHealth 512는 약 51 -> 57, ICL 약 49. QASPER ppl 512는 약 3.43 -> 3.17, ICL 약 3.53 |
| Fig 8 | CTNL(Manchu + Kalamang), Hope-1/2/3 | 그림 판독 근사: 연속 학습에서 ICL (10, 15.5), Hope-1 (12, 26), Hope-2 (14, 29), Hope-3 (19, 32). 단일 언어는 모두 약 (21\~23, 35\~36) |
| Fig 9 | BABILong | 그림 판독 근사: Hope는 1M까지 약 97~98%, 10M에서 약 93%. ARMT·Titans는 1M 뒤 급락 |

- 표 값 일부는 본문 서술과 어긋난다(B9-4).

### B2-7. 보조 논문(MIRAS, ATLAS) 처리

- ATLAS(Omega rule)는 HOPE §5 Eq 68에서 소개만 하고 Hope 식(Eq 86–97)은 쓰지 않는다. 이는 HOPE 본문 전체를 읽고 확인한 것이다. ATLAS 논문 자체는 읽지 않았다.
- MIRAS는 Hope 식이 의존하지 않는다. 다만 「Miras (Memora)」가 HOPE Table 2의 baseline이고, alpha의 방향과 retention 개념의 출처라서 §3~§5.4를 읽었다. MIRAS의 4가지 선택: memory architecture, attentional bias, retention gate, memory learning algorithm. Table 1에서 Titans-LMM은 M_t = alpha_t M_{t-1} - S_t, S_t = eta_t S_{t-1} - theta_t grad L(M_{t-1}; k_t, v_t)로 적힌다(Titans 원문의 부호·alpha 방향과 다름, B9-6). Moneta·Yaad·Memora의 기억 구조는 2층 MLP, expansion 4, GELU, residual + LayerNorm이다(§5.3). 실험 크기는 120M·340M(15B token), 760M(30B), 1.3B(100B)다(§6).
- TTT·LaCT는 HOPE가 chunk 병렬 학습을 미루는 곳이지만 Titans §3.2가 같은 내용을 식으로 적어서(B1-6) 읽지 않았다.

## B3. HOPE를 pretrained backbone에 쓰는 실험 — 본문 전체

### B3-1. 어느 실험이 pretrained 모델을 쓰는가 [저자 보고]

| 실험 | pretrained 사용 | 변형 | 결과 위치 |
|---|---|---|---|
| class-incremental(CLINC, Banking, DBpedia) | 예. Llama3-8B와 「Llama-3B」 | Hope-Attention(attention 유지, MLP를 CMS로) | Fig 6 |
| 수준 수 효과(MK-NIAH, LongHealth 200문항, QASPER) | 예(§9.2 첫 문장이 앞 절의 실험을 Hope-Attention이라고 부른다) | Hope-Attention, 수준 1~4, Lowest Freq 512/2K/8K | Fig 7 |
| CTNL(Manchu + Kalamang) | 예 | Hope-1/2/3 = 추가 memory level 1/2/3 | Fig 8 |
| NIAH, LM, recall, MAD, 형식 언어, BABILong | 아니오. 처음부터 학습(BABILong은 처음부터 학습 후 fine-tune) | Hope(자기 수정 Titans + CMS)와 Hope-Attention | Table 1~5, Fig 9 |

- 결론: 자기 수정 Titans(Eq 83–93)는 pretrained 위에서 검증된 적이 없다. pretrained 실험은 CMS만이다.
- baseline: ICL(같은 15B token 계속 사전학습, MLP 불변), EWC, InCA. 「ICL은 수준 1개인 Hope」(§9.1).

### B3-2. 「CMS를 pretrained 가중치로 초기화」의 정확한 뜻 [저자 보고 + 읽기 한계]

- 정의(§7.3): 사전학습된 MLP block {MLP_pretrained_i}\_{i=1..k}가 있고, 각 수준의 초기 상태를 MLP^(f_i)\_0 = MLP_pretrained_i로 둔다. 이후 Eq 71로 갱신한다.
- 근거 서술: 내부 학습률 eta^(l)\_t -> 0이면 갱신된 block이 초기 상태에 머물러 사전학습 block을 그대로 쓰는 것과 같다.
- 모호한 점(명시 없음): (a) {MLP_pretrained_i} k개가 무엇인지(한 층의 MLP를 k번 복제하는지, 서로 다른 k개 층의 MLP인지). (b) 복제라면 Eq 70의 사슬 MLP(MLP(...MLP(x)))가 원래 함수와 같지 않다. docs/05 §5도 같은 지적을 한다. (c) 어느 층·몇 개 층을 바꿨는지. (d) 새 수준의 추가 파라미터 수. 논문은 어느 것도 답하지 않는다.
- 가능한 해석 [제안, 논문 근거 아님]: R1 층의 pretrained FFN을 가장 낮은 빈도 수준으로 두고 빠른 수준은 residual 가지(초기 출력 0)로 더한다(함수 보존). R2 Eq 74(independent)로 같은 FFN 복사본 k개를 Agg(평균)한다(함수 보존, 파라미터 k배). R3 서로 다른 층 k개를 한 사슬로 묶는다(함수 보존 아님).
- 갱신 시점: 갱신이 forward 안의 test-time 갱신인지, 15B token 계속 사전학습 중의 바깥 갱신만인지 §9.1은 구분해 쓰지 않는다. §7.3 설명으로는 Eq 71이 두 경우 모두에 적용된다.

### B3-3. data·과제·지표·비교 대상·결과 [저자 보고]

| 항목 | 내용 |
|---|---|
| class-incremental | CLINC150(in-scope 150 intent, 23.7K 질의), Banking77(77 intent, 질의 수 3,083으로 적었고 Sleep 부록은 13,083이라 적음, B9-4), DBpedia(70 class, 10K train/1K test) |
| 수준 수 효과 | LongHealth(환자 기록 20건, 건당 5.1K~6.8K words, 질문 200개 표본), QASPER(약 5K QA, 약 1.6K 논문), MK-NIAH(RULER) |
| CTNL | MTOB의 Kalamang과 Manchu를 context로 순차 학습 후 영어 번역. 지표 ChRF. 단일 언어 대 연속 학습 |
| 결과 | 그림으로만 보고(Fig 6~8). Hope가 InCA·EWC·ICL보다 높고, 수준이 많을수록, Lowest Freq이 낮을수록(그림에서 512가 최고) 높다. Hope-3은 연속 학습에서 단일 언어 성능에 근접 |
| 추가 파라미터·계산량 | 명시 없음. 비교에서 Cartridges를 뺀 이유로 Hope의 메모리 사용이 더 크고 계산 비용 구조가 다르다고만 적음 |

### B3-4. 논문이 밝히지 않은 구현 세부(전부 명시 없음)

1. 수준 수 k, 수준별 chunk·갱신 주기, 변환한 층의 수와 위치.
2. §7.3의 {MLP_pretrained_i}가 무엇인지(B3-2).
3. 수준 사이 연결 변형(sequential, nested, independent 중).
4. 내부 학습률 eta^(l)\_t의 형태(상수, 입력 함수, 학습 파라미터). 자기 수정 기억의 eta_t·alpha_t는 입력 함수(Eq 79)지만 CMS 수준의 것은 명시 없음.
5. CMS 갱신에 쓰는 f(.)가 LM 손실의 전체 backward인지 지역 신호인지. kmccleary는 LM head 기반 teach signal로 근사했다(B6).
6. outer optimizer 종류·lr·batch·seq 길이·warmup. 15B token의 자료 구성과 출처.
7. 정규화·residual 처리, 어느 attention을 유지했는지(Llama의 GQA 등).
8. 추론 때 갱신 on/off, 순차 투입 방식(「Llama-3B」가 3.2-3B인지 포함).
9. 그림 값(Fig 6~9)의 표, seed·반복 수, 신뢰구간.
10. 지연·메모리·FLOPs.

## B4. Sleep 논문 (A03, arXiv 2606.03979 v1·v2) — 본문 전체

### B4-1. 문제 설정 [저자 보고, §1, §3.1]

- 연속 학습자에는 train/test 구분이 없고 「active(wake)」와 「sleep」 두 상태를 번갈아 가진다.
- HOPE의 end-to-end 갱신은 online consolidation이다. Sleep은 offline consolidation을 다룬다.
- Sleep = (1) Memory Consolidation(Parameter Expansion + Knowledge Seeding)과 (2) Dreaming(자기 개선).
- 가정: CMS의 MLP block이 sparse MoE(router R^(f_l), expert W^(f_l),1..s_l)다(§3.2 「Without loss of generality」).
- CMS 정의는 HOPE와 같다(Eq 1, Eq 2). 단 Definition 1의 단위 시간은 「가장 느린 module의 한 step」으로 HOPE Definition 2와 다르다(B9-2).

### B4-2. Knowledge Seeding(KS) [저자 보고, §3.2~§3.3, v2 기준]

| 항목 | 내용 | 위치 |
|---|---|---|
| 새 파라미터 | 받는 쪽(더 느린) block l\*에 low-rank expert {A in R^{d x d_low}, B in R^{d_low x d}}(d_low &lt;< d)를 더한다. d_low 값은 명시 없음 | §3.2 |
| 구현 | 새 파라미터를 미리 할당하고 활성화 전까지 forward·backward에서 mask한다 | §3.3 「Note on the Implementation」 |
| sleep 시점 | 각 수준의 chunk 길이의 배수 {C^(1) b, ..., C^(k) b}. 예: 1K 수준 다음이 10K 수준이면 느린 block이 한 번 갱신되기 전에 공고화가 10번 | §3.2 |
| 절차 | (a) Compute: sender block의 base-weight 갱신 theta_new를 누적 gradient(Eq 2)로 계산하되 적용하지 않는다. (b) Consolidate: teacher = 갱신·확장 전 모델 LM_theta, student = theta_new(sender expert는 리셋) + receiver의 새 expert {A,B}를 가진 LM_theta_exp. {A,B}만 KS 목적으로 최적화. (c) Update: base 갱신 적용, sender의 low-rank expert 리셋(synaptic pruning), 새 expert 활성화 | §3.3 (v2) |
| 증류 data | teacher LM_theta가 샘플링해 만든 data D. sleep 중 외부 data 접근은 제한. D의 크기·길이·temperature는 명시 없음 | §3.3 |
| 증류 목적(GKD) | L(theta, theta_exp) = (1 - lambda) E_{(x,y)\~D}[ F(LM_theta &#124;&#124; LM_theta_exp)(y&#124;x) ] + lambda E_{x\~D}[ E_{y\~LM_theta_exp(.&#124;x)}[ F(...)(y&#124;x) ] ] (번호 없음). F의 종류(KL 방향 등)와 lambda 값은 명시 없음. student의 sampling 분포로는 역전파하지 않는다 | §3.3 |
| 학습 대상 | student의 기존 파라미터는 모두 freeze, 확장 파라미터만 갱신 | §3.3 |
| Learning to Imitate | teacher가 만든 dream D_T에서 prefix를 무작위로 뽑고 student가 이어 쓴다. r = gamma r_sem + (1 - gamma) r_abs (Eq 3). r_sem은 frozen 보상 모델이 의미 동일이면 1, 아니면 0. r_abs = 1 - z(d^, d) / max(&#124;d^&#124;, &#124;d&#124;) (z <= z_0이면), 아니면 0 (Eq 4), z는 Levenshtein 거리 | §3.3 |
| KS 목적 | L_KS = E_{x\~D}[ (1 - alpha) E_{y\~student}[ r(y) ] - alpha E_{y\~student}[ D(LM_theta &#124;&#124; LM_theta_exp)(y&#124;x) ] ] (번호 없음). alpha in [0,1]이 증류 대 LTI의 비. 보상 - divergence 꼴이라 최대화하는 목적으로 읽힌다 | §3.3 |
| 값 | gamma, alpha, z_0, 보상 모델의 종류와 크기: 명시 없음 | |

- 이 절차는 context별로 꺼내 쓰는 store가 아니라 시간 순서 공고화다. materials.md §2.4의 판단(「Sleep의 low-rank expert는 공고화 대상이지 context 키로 인출하는 store가 아니다」)과 일치한다.

### B4-3. Dreaming [저자 보고, §3.4, Eq 5]

1. 과제 (C, tau)가 주어진다. C는 정보를 담은 context, tau는 평가 척도다. SEAL 기반이다.
2. context C를 넣고 dream m >= 1개를 생성한다: {DREAM_i} ~ LM_theta(.|C). 생성 때 각 MoE router가 무작위 expert를 하나 더 고른다(v2의 기여 4 「Random Expert Selection」).
3. 중요도 g_i = grad_theta L_SFT(DREAM_i, theta)로 상위 k개와 무작위 b개를 뽑는다. m, k, b 값은 명시 없음.
4. 뽑은 dream마다 격리한 모델 사본을 LoRA로 SFT한다: theta'\_i &lt;- SFT(theta_i, DREAM_i).
5. 보상(Eq 5): 갱신한 모델의 tau 성능이 오르면 1, 아니면 0.
6. 최적화: ReST^EM(SEAL을 따름).
- 값이 나온 곳: ARC(부록 B.3)에서 과제당 dream 60개 생성, 45개 기각, test 때 dream 5개를 독립 적용한다. 지식 주입(CPT n=200)은 passage당 dream 5개를 합쳐 합성 data를 만든다.

### B4-4. Transformer에 적용한 조건과 HOPE에 적용한 조건 [저자 보고]

| 조건 | backbone | 구조 | 평가 | 위치 |
|---|---|---|---|---|
| HOPE 쪽 | Llama-3B, Llama3-8B. 「Hope is augmented with our memory consolidation」. 15B token 계속 사전학습을 ICL baseline에도 같이 적용 | Hope + 공고화. 그림 범례는 「Hope」(HOPE 논문 값을 가져온 것으로 보임)와 「Sleep」 | class-incremental Fig 3, 수준·빈도 Fig 4, CTNL Fig 5, BABILong Fig 6 | §4.1 |
| Transformer 쪽 1 | Qwen3-1.7B, Qwen3-8B | 기억 구조 명시 없음. 공고화만(Dreaming 없음) | AIME-24/25, HMMT-25 average@16(Table 2), 절제(Table 1) | §4.1 |
| Transformer 쪽 2 | 「SEAL의 모델과 parameter를 따른다」, 모델 이름은 명시 없음(SEAL은 Qwen2.5-7B) | Sleep(Transformer) = 두 수준 기억, Sleep(Transformer + four-level) = 네 수준. Dreaming 포함 | SQuAD no-context 정확도(Table 3) | §4.1 |
| 소형 | Llama-3.2-1B | Dreaming 중심 | ARC few-shot(Table 4) | 부록 B.3 |

- 즉 「Sleep은 HOPE 전용이 아니다」는 Table 1~3의 Transformer 행이 근거다. HOPE 없이 Sleep만 켠 행은 있고, HOPE에 Dreaming을 올린 행은 Table 3의 「four-level」이 가장 가깝다고 읽을 수 있다 [제안: 해석]. 그 수준 구성의 정의는 명시 없음이다.

### B4-5. v2 Table 3이 비교하는 것 [저자 보고, v1과 값 동일]

- 제목: Knowledge Incorporation Performance across Passage Settings. SQuAD no-context 정확도. 열: Single Passage(n = 1), Continued Pretraining(n = 200, 질문 974개). 행과 값:

| 행 | n=1 | n=200 |
|---|---|---|
| Base model | 31.9 | 31.9 |
| Fine-tuned Model with No Dreaming | 33.4 | 32.0 |
| SEAL | 46.7 | 43.2 |
| Sleep (Transformer) | 48.1 | 44.3 |
| Sleep (Transformer + four-level) | 48.9 | 46.2 |
| removing gradient-based selection | 47.1 | 45.2 |
| removing random expert | 48.0 | 44.7 |
| removing Dreaming | 35.7 | 36.2 |

- 비교하는 것: Dreaming의 유무와 구성(선택, random expert), 기억 수준 수(2 대 4), SEAL과의 대비. HOPE 행은 없다.
- 표에서 가장 큰 차이는 Dreaming이다. Dreaming을 빼면 n=1에서 12.4 point(35.7 대 48.1), n=200에서 8.1 point(36.2 대 44.3) 낮다. 선택·random expert 절제 행이 2수준과 4수준 중 어느 행에서 뺀 것인지는 명시 없음이다. 4수준 행(48.9/46.2) 기준이면 선택 제거 -1.8/-1.0, random expert 제거 -0.9/-1.5다. 2수준 행(48.1/44.3) 기준이면 선택 제거 -1.0/+0.9, random expert 제거 -0.1/+0.4다. 표본 수와 seed 수가 명시 없음이라 이 작은 차이의 유의성은 알 수 없다.
- 이 표의 SEAL 행은 SEAL 원 논문의 보고값과 다르다(B9-8).

### B4-6. 하이퍼파라미터(표에 있는 값 전부) [저자 보고]

| 항목 | GRPO | SFT | Sleep | 위치 |
|---|---|---|---|---|
| Learning Rate | 5e-6 | 5e-6 | 5e-6 | 부록 Table 5 |
| Effective Batch Size | 32 | 32 | 32 | |
| Training Steps | 500 | 100 | 100 | |
| LoRA Rank | 64 | 64 | 64 | |
| LoRA Alpha | 128 | 128 | 128 | |

- Table 5는 수학 추론 비교(Table 2)에 대응한다. Hope·Llama 실험이나 지식 주입의 값은 아니다.
- 추가 용량: 「차원 64의 MLP block 5개」이고 active 파라미터 수는 backbone과 같다(8B 또는 3B)(부록 B 첫 문단). 「5 MLP blocks with dimension 64」가 5개의 low-rank expert(d_low = 64)인지는 논문이 풀어 쓰지 않았다 [제안: 이렇게 읽는다].
- 그 밖의 값(lambda, alpha, gamma, z_0, k, b, m, d_low, expert 수, router 종류, 변환한 층)은 명시 없음.

### B4-7. 평가 과제·지표·결과 [저자 보고, 표 번호는 v2]

| 표 | 과제 | 값 |
|---|---|---|
| Table 1(절제, Qwen3-8B, average@16, AIME-24/AIME-25/HMMT-25) | 수학 추론 | Sleep 79.2/69.0/46.1. - Imitation Learning 76.8/67.9/45.0. - Semantic Reward 78.9/69.2/44.5. - w/o Expansion 78.2/67.9/44.9. OPSD 76.6/67.4/45.1. OPSD + Expansion 77.9/68.2/45.9 |
| Table 2 | 수학 추론 | Qwen3-1.7B: Base 49.8/34.5/25.7, SFT 47.3/36.1/22.9, GRPO 51.0/38.6/26.1, OPSD 51.6/40.0/28.1, Sleep 53.2/40.2/29.3. Qwen3-8B: Base 73.8/68.1/42.4, SFT 75.5/66.4/43.7, GRPO 76.4/68.1/44.9, OPSD 76.6/67.4/45.1, Sleep 79.2/69.0/46.1 |
| Table 3 | 지식 주입 | B4-5 |
| Table 4 | ARC few-shot 성공률(%) | ICL 0, TTT 10, SEAL 72.5, Sleep 80 |
| Fig 3 | class-incremental | 그림 판독 근사: CLINC Llama3-8B에서 Hope 약 93, Sleep 약 97 |
| Fig 4 | 수준·빈도 | HOPE 논문 Fig 7과 같은 축(수준 1~4, Lowest Freq 512/2K/8K), Cartridges 기준선 추가. 그림 판독 근사: QASPER ppl 약 2.45 -> 2.1(4수준), LongHealth 약 51 -> 59 |
| Fig 5, Fig 6 | CTNL, BABILong | 그림. CTNL은 Sleep-1/2/3, BABILong은 「Llama + Sleep」 곡선이 10M에서 약 91% |

- 본문의 두 추세: 공고화 단계가 많을수록 좋고, 가장 낮은 빈도(lowest frequency)를 올리면 성능이 떨어진다(§4.1).

### B4-8. 망각·간섭에 관한 결과 [저자 보고]

- CTNL(연속 학습): ICL은 사전학습 동작으로 되돌아가고, Sleep은 공고화 단계가 늘수록 단일 언어 성능에 가까워진다. SFT와 Cartridges는 적어도 한 언어에서 ICL보다 나빠 그림 밖에 있다(수치 없음).
- Dreaming의 반복 자기 개선이 망각을 부른다는 위험을 인정하고 두 단계 설계가 더 견고하다고 주장한다(§3.4). 이를 직접 재는 표는 없다.
- 원 능력(일반 perplexity 등)의 보존을 재는 지표는 명시 없음.

### B4-9. 계산 비용에 관한 서술 [저자 보고, 부록 B.5]

- 같은 step 수에서는 SFT가 Sleep보다 약 4배 효율적이다(성능은 비교 불가라고 적음).
- 같은 목표 성능에 도달하려면 SFT가 Sleep의 4.3배(AIME-24), 3.6배(AIME-25), 4.8배(HMMT-25) wall-clock이 필요하다.
- GPU 종류, GPU-시간, sleep 단계별 비용 표: 명시 없음.

### B4-10. v1과 v2의 차이 [본문 전체 diff]

| 항목 | v1 | v2 |
|---|---|---|
| 저자 | Behrouz, Hashemi, Mirrokni | Adel Javanmard 추가 |
| §3.3 절차 | teacher = 확장 전, student = 확장 + base 갱신 후로만 정의 | compute-consolidate-update 3단계로 구체화. teacher는 base 갱신 전, student는 갱신 후 base + sender expert 리셋 + 새 expert |
| 기여 항목 | 4개 | 「Random Expert Selection for Dreaming」 추가(5개) |
| KS 목적 문구 | 「the knowledge seeding (KS) objective」 | 「our on-policy knowledge seeding (KS) objective」 |
| 표 값 | 49행 | 49행, v1과 모두 같다 |

- 따라서 v1과 v2 사이에 실험 결과는 바뀌지 않았다. 구현자가 따를 판본은 v2다(절차가 더 정확하다).

### B4-11. 보조 읽기: SEAL (A45, v2 2025-09-18, 본문 일부) — Dreaming이 따르는 설정

| 항목 | 값 | 위치 |
|---|---|---|
| 구조 | 바깥 RL(ReST^EM)이 self-edit 생성을 학습, 안쪽은 self-edit으로 LoRA SFT | §3 |
| 지식 주입 모델 | Qwen2.5-7B base, SQuAD v1.1 | §4.2, 부록 B.1 |
| RL | ReST^EM 2 round, round당 context 50개, context당 self-edit 5개(temperature 1), 각 3 seed로 평가 = 750 inner loop. 2xH100에서 약 6시간 | 부록 B.2, B.5 |
| RL SFT | batch 10, 2 epoch, lr 3e-4, LoRA rank 64 alpha 128, 모든 MLP·attention 투영 | 부록 B.2 |
| inner SFT 탐색 공간(단일 passage) | LoRA r {32,64}, alpha {32,64}, lr {1e-4,3e-4,5e-4,1e-3,2e-3}, epoch {1,5,10,15,20}, batch {1,4} | 부록 Table 3 |
| CPT n=200 탐색 공간 | epoch {1,3,5}, batch {1,4,8,16} | 부록 Table 4 |
| ARC | Llama-3.2-1B-Instruct, 훈련 11 과제, 평가 8 과제, 과제당 self-edit 15개로 학습, 평가 때 5개. RL SFT lora_rank 16 alpha 16 epoch 8 batch 5 lr 5e-5. 전체 ReST^EM 약 2~3시간(GPU 1장) | 부록 A |
| SEAL 보고값 Table 2 | Single: Base 32.7, Passage 33.5, +Synthetic 39.7, +GPT-4.1 46.3, SEAL 47.0. CPT n=200: 32.7, 36.0, 50.6, 59.4, 58.2. n=2067: 29.0, 31.2, 43.4, 49.2, 46.4 | §4.2 |
| SEAL 보고값 Table 1 | ICL 0, TTT + Self-Edit(RL 없음) 20, SEAL 72.5, Oracle TTT 100 | §4.1 |

- 평가 채점은 gpt-4.1-2025-04-14로 한다(유료 API). P1이 이 방식을 그대로 쓰면 비용이 든다(부록 B.4).

## B5. Titan-Llama (A04, arXiv 2610.19210 v1; 코드 sarahpannn/titans-pytorch pin c60b4efa…)

확인 수준: 논문 본문 전체. 코드 열람(경로는 각 항목). 코드 실행 0회.

### B5-1. 어떤 pretrained 모델에, 어디에, 어떻게 붙였는가

| 항목 | 논문 | 코드(pin) |
|---|---|---|
| 모델 | Llama-3.2-1B-Instruct(§4) | base 「unsloth/Llama-3.2-1B-Instruct」(configs/\*/training_config.json). 16층, d=2048, query 32 head, KV 8 head, head_dim 64 (config 합산 시 일치) |
| 변환 층 | 처음 4개 층(§4 첫 문단) | neural_memory_layers = [0,1,2,3] |
| 변환 내용 | 변환 층을 blockwise(segmented) attention으로 바꾸고 KV head마다 NMM 1개. 나머지 층은 full attention | TitanDecoderLayer(titan_llama.py)가 HF layer의 mlp, input_layernorm, post_attention_layernorm 객체를 그대로 재사용하고 SegmentedAttention에 q/k/v/o 가중치를 복사 |
| 읽기 | O^ = lambda^ O^\_hist + (1 - lambda^) O_local, lambda^ = sigma(W_lambda^T RMSNorm(q) + b_lambda) (식 번호 없음; §3.1 Eq 1은 정확한 attention 분해) | \_blend_memory(titans_pytorch/mac_transformer.py): out.lerp(memory_out, history_mass). 변환 층의 attention 출력(o_proj 앞)에서 head·channel별로 섞는다. history_mass = sigmoid(history_mix_proj(context) + history_mix), context = 층 입력 정규화 hidden |
| 질의·기억 head | | query 32 head가 KV 8 head의 기억을 그룹으로 공유(retrieve_heads 32, heads 8) |
| segment | 512(주), 1024, 2048(§4.4) | segment_len = neural_memory_segment_len(둘이 달라지면 오류) |
| NMM 구조 | 「3층 신경망, hidden 64, GELU」(A.2) | MemoryMLP(dim=64, depth=3, expansion 1.0): 64x64 행렬 3개, 편향 없음, 층 사이 GELU. KV head마다 한 벌 |
| 쓰기 단위 | chunk마다 한 번. 여러 chunk에 걸친 offline 변형도 씀(§3.2) | chunk 512 token. neural_memory_batch_size 1024 token마다 가중치를 재기준(rebase). 한 batch 안의 chunk gradient는 같은 시작 가중치에서 계산 |
| 읽기 시점 | 「이전 chunk까지 누적한 상태로 읽는다」 | 직전 chunk 상태로 읽는다(retrieve_chunk_alignment=token_shift). 위치 < chunk_size에서는 읽기와 lambda를 모두 0으로 마스크 |

### B5-2. 초기화가 원래 함수를 보존하는가

- 논문: 보존한다는 서술은 없다. 「backbone은 frozen」이라고만 쓴다. §3.1은 「이 항등식이 history attention을 손실 없이 압축할 수 있다는 뜻은 아니다」라고 적는다.
- 코드(설정 seg512_pretrain 기준) [코드 열람: titan_llama.py, titans_pytorch/neural_memory.py]:
  1. segmented attention의 q/k/v/o는 HF 가중치 복사.
  2. NMM: memory_identity_init=true. 앞 (depth-1)개 행렬은 I, 마지막 행렬은 gelu_gain = 2^(depth-1)에 I를 곱한 것. identity=false이면 마지막 행렬을 pretrained K->V 선형 사상의 최소제곱해로 맞춘다(initialize_kv_memory).
  3. lambda 게이트: history_mix_proj 가중치 0, history_mix 편향 = logit(history_mix_init). 설정 값 0.05라 초기 lambda 약 0.05.
  4. value residual mix(층 1~3): 가중치 0, 편향 -10(sigmoid -10 약 4.5e-5).
- 결론 [코드에서 읽은 것]: 변환 층의 출력은 첫 segment(위치 < chunk_size) 안에서만 원 함수와 같다(읽기 마스크). 그 뒤에는 (a) 오래된 token의 attention이 잘려 원 함수와 달라지고 (b) lambda 0.05의 NMM 읽기가 섞인다. 함수 보존은 첫 segment에서만 성립한다.
- 코드에는 Titan-Llama 고유 시험이 없다. tests/test_titans.py에서 titan_llama, TitanDecoderLayer, TitanLLaMA를 grep하면 0건이다.

### B5-3. 학습하는 파라미터와 고정하는 파라미터

| 구분 | 내용 | 근거 |
|---|---|---|
| 학습 | neural_memory.\* 전부: memory_model_parameters(KV head마다 3개 행렬의 초기 fast weight), to_adaptive_step, to_momentum, to_decay_factor, history_mix, history_mix_proj. 그리고 to_learned_v_mix(층 1~3) | titan_llama.py freeze_backbone() |
| 고정 | HF backbone 전부(embedding, 변환 층의 복사본 q/k/v/o, MLP, norm, LM head), persistent memory, 구조용 template memory_model | 같은 함수 |

- 논문: 추가 학습 파라미터 17.23M(§A.2), 전체의 약 1%(§1).
- 코드 합산(어림, 실행 없음): 층당 history_mix_proj 2048x2048 = 4,194,304 + history_mix 2,048 + 세 Linear(512->8) 4,104 x 3 = 12,312 + NMM 3 x 8 x 64 x 64 = 98,304 -> 4,306,968. x 4층 = 17,227,872 = 논문의 17.23M과 일치한다.
- 즉 17.23M의 약 97%(16.78M)가 lambda 게이트 투영이고 NMM 자체는 0.39M이다. 논문은 이 구성을 밝히지 않는다.

### B5-4. 학습 data·규모·절차 [논문 부록 A + 설정 파일]

| 단계 | 자료 | 규모 | NM 그룹 lr | 근거 |
|---|---|---|---|---|
| 1 사전학습 | 「longalign_fineweb_pretrain」. 논문은 FineWeb 1B token, 최대 16K, packed | total_tokens 1.0e9. batch 64 x 16,384 = 1,048,576 token/step -> 약 954 step(어림: 1.0e9 / 1,048,576) | 5e-4, cosine -> 1e-5, warmup 10 step(시작 1e-5), wd 0.01, betas (0.9, 0.95) | A.1, config |
| 2 gold SFT | LongAlign 최대 9,984 + LoongRL(hotpotqa_qwen_0_2500) 2,496 | total_tokens 419,430,400, batch 128 -> 약 200 step(어림) | 1e-4, warmup 5, 최소 2.5e-6 | config |
| 3 QuALITY SFT | QuALITY train 7,569 예. A/B/C/D 객관식, 정답 글자에만 loss | total_tokens 124,010,496, batch 128 -> 약 59 step(어림) | 1e-4 | config, sft_kvwrite_quality_mc.py |

- 공통: backbone frozen, FP32 master weights AdamW(fp32_adamw.py), grad_clip 10, 보조 손실 없음(main). 손실은 next-token. 사용 GPU 종류·개수·시간은 논문과 코드 모두 명시 없음.
- 어림: 세 단계 token 합 = 1.0e9 + 0.419e9 + 0.124e9 = 1.543e9. backbone이 frozen이어도 activation gradient가 필요하므로 token당 약 4 x N FLOPs로 보면(forward 2N + backward의 activation 몫 2N 가정) 4 x 1.236e9 x 1.543e9 = 약 7.6e18 FLOPs다. 이것은 가정이 붙은 어림이며 저자 보고가 아니다.
- 증류는 시도 후 포기했다고 적는다: 「backbone의 historical attention 출력을 NMM에 증류하는 것은 규모화가 어렵고 효과가 없었다」(§4.1). 최종 목적은 next-token loss다.

### B5-5. inner loop와 gradient 흐름 [코드 열람: titans_pytorch/neural_memory.py store_memories, forward]

- 쓰기 손실: token별 (M(k) - v)^2의 feature 평균을 token별 학습률 가중치로 합한다. 닫힌 형 gradient를 쓴다(memory_grads).
- 학습률: adaptive_lr = sigmoid(Linear(k)) x max_lr. 설정 neural_memory_inner_learning_rate = 1.0(클래스 기본 0.0025).
- gradient 안정화: per-sample gradient norm에 softclamp(max_grad_norm = 1.0).
- momentum: sigmoid(Linear(chunk 평균 key))를 계수로 하는 associative scan(Titans Eq 10의 S_t).
- decay: sigmoid(Linear(chunk 평균 key)). 갱신식은 W_t = (1 - decay_t) W_{t-1} + decay_t W_slow + S_t이며 W_slow는 학습된 초기 가중치다. 즉 0이 아니라 W_slow로 붕괴한다. 논문의 식(M_c = (1 - alpha_c) M_{c-1} + S_c)과 다르다(B9-9).
- gradient 흐름: detach_inner_grads=false(설정)이면 outer 손실이 inner gradient 계산을 통과한다(2차 미분). 클래스 기본 true는 inner gradient의 재료(가중치, key, value)를 detach하고 학습률(eta)만 미분 가능하게 둔다(1차 근사). 논문은 어느 쪽인지 말하지 않는다.
- 상태는 forward 호출 사이에서 detach된다(detach_mem_state=True). 한 호출의 시퀀스 안에서는 갱신 경로가 그래프에 남는 것으로 읽힌다(코드 읽기에서 그렇게 보인다는 뜻이며 실행 확인은 없다).
- generate()는 항상 reset_memory_states()를 부른다. generate_with_titan_memory의 reset_memory 기본값도 True다. 세션을 이어 쓰려면 reset_memory=False 경로를 따로 검증해야 한다(docs/05 §6과 같은 지적).

### B5-6. 평가와 결과 [저자 보고]

| 항목 | 값 | 위치 |
|---|---|---|
| 초록 | segmented attention 대비 QuALITY 23.87% -> 40.51%, LongHealth 14.50% -> 40.75% | 초록. 23.87과 14.50에 대응하는 본문 표는 못 찾음(B9-9) |
| chunk 크기(Fig 3 좌) | QuALITY 40.5(512), 41.5(1024), 42.1(2048). LongHealth 40.8, 41.2, 46.0. full attention은 QuALITY 약 43, LongHealth 약 54(그림 판독 근사). 부록 Table 3의 full attention은 43.34 +- 1.08, 54.25 +- 2.49 | Fig 3, 부록 Table 3 |
| RULER S-NIAH(Table 1, 8K/16K/32K) | Titan-Llama pass-key 100/100/100, number 96/78/88, UUID 92/86/48. Full attention 100/100/100, 99/100/100, 64/64/83. Mamba-2 pass-key 99/49/26. Gated DeltaNet 100/50/26. 상대 decode 시간 Titan-Llama 0.689, Mamba-2 2.70, Gated DeltaNet 2.59, Full 1.00 | Table 1 |
| RULER 계열별(Table 2, chunk 512, 4K/8K/16K/32K) | single needle 97.3/96.0/88.0/78.7, multi-key 91.3/88.0/66.7/39.3, multi-query 96.5/90.5/70.5/34.5, multi-value 88.0/81.0/63.0/53.0, FWE/CWE 53.4/44.9/32.7/24.8, HotpotQA 40.0/46.0/28.0/26.0. Segmented attention(NMM 없음): single needle 10.7/0/0/0, multi-key 전부 0 | Table 2 |
| LM과 지연 | Pile에서 1024 segment가 16K~128K 구간 NLL 차이가 0 아래(학습 길이 16K). A100 batch 1 decode가 full attention, Mamba-2, Gated DeltaNet, In-Place TTT보다 빠름. prefill 20% 이상 빠름(5개 층 변환), decode 37% 빠름(중간 길이), 정상상태 decode 메모리 24% 낮음 | Fig 2, Fig 4, 초록 |

- 비교 대상: full attention, segmented attention(NMM 없음), Mamba-2, Gated DeltaNet, LaCT, TTT-E2E, In-Place TTT.
- 저자가 밝힌 한계: 32K(학습 길이 16K 밖)에서 하락, multi-value가 약함, 부분 변환 때 prefill peak 메모리가 full attention보다 큼, 계산 제약으로 넓은 탐색을 못 함(§4.2, §4.3, A.2).

### B5-7. 위험 표지: NMM이 유일한 장거리 경로일 때 [저자 보고, 부록 C.1 Table 3, Table 4]

| 설정 | single needle(4K/8K/16K/32K) | QuALITY | LongHealth |
|---|---|---|---|
| 주 설정(뒤 12개 층 full attention) Titan-Llama | 97.3/96.0/88.0/78.7 | 40.5 | 40.8 |
| 주 설정, NMM 없음(segmented만) | 10.7/0/0/0 (Table 2) | 23.87 (초록 값, 대응 표 없음, 주 설정의 baseline으로 추정) | 14.50 (같음) |
| 뒤 층도 local window만, Titan-Llama | 1.0/4.7/4.0/1.7 | 35.2 | 32.3 |
| 뒤 층도 local window만, NMM 없음 | 0.0/3.3/1.3/0.7 | 26.8 | 15.8 |
| full attention | 100/99.3/100/99.3 | 43.34 | 54.25 |

- 읽는 법: NMM이 있으면 single needle이 0\~10.7%에서 78.7\~97.3%로 오르지만, 그 성능은 뒤 층의 full attention이 있는 설정에서만 나온다. NMM만이 경로인 설정에서는 RULER 계열 대부분이 5% 아래다(부록 Table 4, FWE/CWE 4K 23.6, HotpotQA 4K 20.0, SQuAD 4K 27.3은 예외).
- 저자는 Table 4 캡션에서, 이 설정의 NMM이 주 설정에서 뒤 층의 full attention으로 얻던 정보를 복원하지 못한다고 쓴다.
- 해석 [제안, 논문이 말하지 않음]: 주 설정의 NMM은 값을 직접 저장·회수하기보다 뒤 층의 attention이 원문 token을 찾도록 돕는 표현을 만들 수 있다. P1에서 「fast weight만으로 정보를 회수한다」를 증명하려면 이 설정에서의 값이 출발점(낮음)이라는 점을 계획에 적어야 한다.
- 이 점은 HOPE의 Hope-Attention(attention 유지 + CMS)에도 비슷하게 적용될 수 있다. 같은 질문에 대한 HOPE 논문의 직접 증거는 없다(attention이 유지된 설정만 보고).

### B5-8. 코드의 구조(읽기 참조용)

| 경로 | 이름 | 역할·붙이는 지점 |
|---|---|---|
| titan_llama.py | TitanLLaMAConfig | 설정 dataclass. 핵심 필드: segment_len, neural_memory_layers, neural_memory_batch_size, neural_memory_depth, detach_inner_grads, memory_identity_init, history_blend, history_mix_init, freeze_backbone |
| titan_llama.py | TitanDecoderLayer | HF LlamaDecoderLayer 대체. forward -> forward_core. 붙이는 지점: backbone.model.layers[idx] = TitanDecoderLayer(...) (from_pretrained_llama) |
| titan_llama.py | TitanLLaMAForCausalLM | from_pretrained_llama, freeze_backbone, reset_memory_states, generate, generate_with_titan_memory, build_kv_cache |
| titan_llama.py | TitanWindowCacheLayer | 창 크기만 보관하는 KV 거울(HF의 길이 계산용) |
| titans_pytorch/neural_memory.py | NeuralMemory | store_memories(쓰기), retrieve_memories·forward(읽기), initialize_kv_memory(초기화), memory_grads(닫힌 형 gradient), \_store_sequence(chunk·batch 경계) |
| titans_pytorch/memory_models.py | MemoryMLP | 기억 구조(per-head ParameterList) |
| titans_pytorch/mac_transformer.py | SegmentedAttention | \_memory_to_heads, \_blend_memory, flex attention 경로 |
| train_titan_llama.py | TrainingConfig, create_model_and_optimizer | param group 분리(NM 그룹 대 나머지), FP32AdamW, 코사인 schedule |
| scripts/pretrain.py | main | configs의 json을 골라 학습(--dry-run으로 설정 출력) |
| sft_kvwrite_quality_mc.py | QualityMCSFTDataset | QuALITY 객관식 SFT |
| configs/seg{512,1024,2048}\_{pretrain,gold_sft,quality_sft}/training_config.json | | 9개 설정 |

### B5-9. pin 확인

- c60b4efaa3a3c6df4deebd57cbccf75947b87cad는 존재한다. 2026-12-03에 clone한 main의 HEAD이며 titan-llama-core 분기와 같다. commit 메시지 「Add Titan-Llama support」, 2026-10-08.
- 다른 분기: overhaul(마지막 commit 2026-04-02, pin보다 60개 commit 앞서 갈라짐, 12개 뒤), debug_evals(2025-12-08). 이 둘은 파일 목록과 diff 요약만 보았다. 읽지 않았다.
- 라이선스: MIT, Copyright 2025 Phil Wang. pyproject는 「titans-review-artifact, Anonymous code artifact」다. 논문은 코드가 GitHub에 있다고 쓰지만 저자 소유 저장소인지는 논문에 없다.
- 이 코드는 docs/05 §6의 검토 항목과 일치한다: TitanDecoderLayer가 hf_layer.mlp를 재사용함, freeze_backbone의 이름 규칙(neural_memory와 to_learned_v_mix만 학습), generate의 항상 reset, position이 token 시계.

### B5-10. 논문과 코드가 밝히지 않은 것(명시 없음)

- 학습에 쓴 GPU 종류·수·시간, optimizer step 수의 확인값, seed 수, 평가의 표본 수.
- 층 위치(처음 4개)를 고른 이유와 층 위치 절제. Fig 4는 변환 층 수만 바꾼다.
- segmented attention 변환이 모든 이전 층의 hidden 표현을 바꾼다는 점의 영향(§3.3이 해석이 복잡해진다고만 씀).

## B6. 커뮤니티 구현 (읽기 전용)

### B6-1. kmccleary3301/nested_learning (A79) — 코드 열람

- 상태: HEAD 56463f3(2026-02-25), 38 commit, Apache-2.0. README 상단 배지는 「mechanism-level reproduction」이다. 별 711(2026-12-02 materials 기록).

| 모듈 | 내용 |
|---|---|
| src/nested_learning/levels.py | LevelSpec(name, update_period, warmup_steps, jitter, optimizer_key), LevelClock(tick, should_update) |
| src/nested_learning/cms.py | CMSBlock = LayerNorm + Linear(d -> 4d) + GELU + Linear(4d -> d), residual, delta norm clip 1.0. CMS는 levels 순서대로 사슬(빠른 수준이 앞) |
| src/nested_learning/titan/self_modifying.py | SelfModifyingTitans(Eq 83–93). 기억 6개(k, v, q, eta, alpha, memory), 각 2층 residual MLP(hidden = dim, 편향 없음). 갱신: w2 &lt;- w2 (alpha I - eta k k^T) - eta g2, w1 &lt;- alpha w1 - eta g1. chunk 안 token별 gradient를 chunk 시작 상태에서 vmap(grad)로 계산 |
| src/nested_learning/fast_state.py | meta + delta 구조: 학습 파라미터(meta)는 갱신하지 않고 context별 delta만 쓴다. forward는 meta + delta를 쓰고 쓰기는 delta에만 한다. CMSChunkBuffer로 chunk 주기를 호출 사이에 유지 |
| src/nested_learning/hope/block.py (1973줄) | HOPEAttentionBlock, HOPESelfModBlock, HOPEBlock, \_CmsBuffer. 구조만 보았다 |
| src/nested_learning/optim/ | manager.py(수준별 optimizer tick), deep.py(nl_l2_precond: 문맥 벡터에 직교하게 gradient를 사영), m3.py(M3) |
| src/nested_learning/memorize.py | test-time memorization(경로와 surprise 임계 제어) |
| src/nested_learning/training.py (1600줄) | teach signal 계산, online chunking, algorithm_mode. 구조만 보았다 |

- 설정 값(configs/pilot.yaml): dim 512, 12층, 8 head. cms_levels update_period 1/4/32/128(fast, mid, slow, ultra), titan_level update_period 8. optimizers deep_momentum(lr titan 6e-4, cms 3e-4, beta 0.9, beta2 0.999, variant nl_l2_precond). teach_scale 0.10, teach_clip 5.0, surprise_threshold 0.02. outer optimizer muon(lr 2.5e-4, wd 0.02). seq 2048, steps 246,667(설정 값, 실행한 결과 아님). configs/hope/pilot_selfmod.yaml: self_mod_chunk_size 8, self_mod_chunk_size_memory 64.
- 이 값들은 논문 값이 아니라 구현자의 설정이다.

### B6-2. 구현자가 논문과 다르다고 밝힌 점·선택(docs/PAPER_COMPLIANCE.md, IMPLEMENTATION_STATUS.md)

| 항목 | 구현 | 논문 |
|---|---|---|
| 쓰기와 gradient | 기본 two_pass_stopgrad_updates: 읽기는 미분 가능, 쓰기는 no_grad로 따로. boundary_state_grad_through_write는 실험적(단일 프로세스, 제약 많음) | 명시 없음(HOPE는 inner 갱신의 backprop 여부를 쓰지 않음) |
| CMS 갱신 신호 | teach signal: LM head 가중치로 dL/dh를 근사, 층별 delta도 autograd로 계산해 각 block으로 전달 | f(.)는 「optimizer의 오차 성분」이라고만 씀(Eq 71) |
| CMS 갱신 목적 | 「gradient-shaping」: target = stopgrad(prediction - delta)로 두어 손실의 gradient가 delta에 비례하게 함, chunk 합(sum) 축약 | 합산 Eq 71 |
| CMS block 구조 | LayerNorm 기본 켬(cms_use_layernorm) | 정규화는 식에서 생략(「clarity」) |
| 자기 수정 | q는 고정 투영(adaptive_q=false), local conv window 4, skip 항 끄기(mechanism-auditing preset), momentum 기본 0.0 | q는 non-adaptive(본문)이나 Eq 83에는 M_q가 있음, conv window 4(§8.3), momentum은 Eq 88에 없음 |
| surprise gating | 기본 l2 (loss, logit_entropy 선택). chunk 수준 gate 뒤 token 마스크 | HOPE 본문은 surprise를 gradient의 이름으로만 쓰고 쓰기 gate를 정의하지 않는다(본문 전체 확인). gate는 구현자가 더한 것이다 |
| 분산 | DDP는 online update와 per-layer teach signal을 끈다. FSDP는 offline update만 | 해당 없음 |
| 결과 | 논문 규모 결과 재현은 목표 아님. Sleep 구현 없음 | |

- 논문 판본: 구현자는 google_papers/Nested_Learning_Full_Paper/Nested_Learning_Full_Paper.md(SHA-256 7524af07…)를 기준이라고 적고 그 식 번호(Eq 83–93, Eq 91)는 arXiv v1과 맞는다. 그 파일은 공개 저장소에 없다. 저장소에 있는 google_papers/Nested_Learning/Nested_Learning.md는 SHA-256 37454a76…으로 지정 해시와 다르고 23쪽 NeurIPS 본문판의 변환본이다(식 번호가 다르다).

### B6-3. 시험 범위(tests/)

- 단위 시험 목록(PAPER_COMPLIANCE 검증 절차): teach signal 정렬, CMS chunk 누적·주기·partial flush·호출 간 cadence, online chunking, attention cache, 자기 수정의 local conv·고정 q·residual MLP 구조·DGD 선형 식·gradient 흐름, fast state의 meta 불변·meta gradient, M3, 분산 fail-fast, streaming contract.
- 실행해 본 것은 없다. 시험 이름만 읽었다.

### B6-4. 코드를 가져다 쓰지 않고 읽기 참조로 쓸 때 볼 파일(우선순위)

1. docs/PAPER_COMPLIANCE.md와 STREAMING_CONTRACT.md(구현자가 쓴 논문 대응과 이탈).
2. src/nested_learning/titan/self_modifying.py(Eq 83–93의 한 해석, 411~632줄이 갱신 핵심).
3. src/nested_learning/cms.py와 levels.py(92줄·94줄).
4. src/nested_learning/fast_state.py(meta + delta. schema = context별 delta라는 P1 가설과 가장 가까운 구현).
5. tests/test_cms_delta_rule.py, test_selfmod_dgd_linear.py, test_fast_state_meta_grads.py(시험이 요구하는 불변식).
6. src/nested_learning/hope/block.py의 \_CmsBuffer(chunk 주기 처리).
- Apache-2.0은 고지 유지 같은 조건 아래 복사·수정을 허용한다. 이 저장소가 코드를 가져오는 것을 허용하는지는 정책 문제다(materials.md §2.3의 제안은 읽기 참조만).

### B6-5. lucidrains/titans-pytorch (비공식, MIT, HEAD 35a549f 2026-11-04) — 코드 열람(구조만)

- titans_pytorch/neural_memory.py(1107줄), memory_models.py(248줄), mac_transformer.py(923줄), implicit_mlp_attention.py, nested_attention.py. tests/test_titans.py.
- NeuralMemory 기본: default_model_kwargs depth 2, expansion_factor 4. Titan-Llama 포크는 이 위에 depth 3, expansion 1, per-head, bypass_projections, heterogeneous_qkv, history_mix, initialize_kv_memory, 닫힌 형 gradient 등을 더했다(포크가 neural_memory.py를 1935줄로 늘림).
- README는 「Unofficial implementation of Titans」라고 적는다. 저자 코드로 표기 금지(catalog A01의 note와 같다).

### B6-6. 읽지 않은 커뮤니티 저장소

- A80(smallhours19), A81(obekt), A82(Ray0907), A83, A84, A85, A88: README 수준(materials.md) 그대로다. 이번에 다시 읽지 않았다. A82 README는 식 번호를 「Eq 28-29(delta rule), Eq 30-31(CMS)」로 인용하는데 이는 NeurIPS 본문판의 번호이고 arXiv v1(Eq 86–88, 70–71)과 다르다(B9-1).

## B7. 「재현 수준」 정의안 [제안]

### B7-1. materials.md §2.6의 WRL-0~3을 고치는 이유 [제안]

- WRL-0은 「구성요소 단위 구현(처음부터 학습)」, WRL-1은 「pretrained 초기화 경로」, WRL-2는 「Knowledge Seeding」, WRL-3은 「Dreaming」이다. 한 척도에 서로 다른 구성요소 목록이 섞여 있다.
- 「HOPE: WRL-1, Sleep: WRL-2」라고 적어도 NMM의 갱신 규칙을 어디까지 옮겼는지, CMS의 갱신 신호가 무엇인지는 알 수 없다.
- docs/09 P1-T17은 이미 구성요소별 네 값(구조만 / 갱신 규칙까지 / 학습 절차까지 / 없음)을 요구한다. 이 네 값에 0~3을 붙이는 것이 가장 가깝다.

### B7-2. 척도(구성요소마다 적용) [제안]

| 수준 | 이름 | 뜻 | 대조 방법 |
|---|---|---|---|
| 0 | 없음 | 그 구성요소를 구현하지 않았다. 결과 문구에 「없음」으로 남긴다 | |
| 1 | 구조만 | 논문의 모양(층, 연결, 차원)은 같다. 갱신 규칙 또는 학습 절차가 다르고 무엇이 다른지 적는다 | shape·연결 시험 |
| 2 | 갱신 규칙까지 | 논문의 갱신 식을 식 번호로 대조할 수 있다. 학습 절차(자료, 규모, 초매개변수)는 줄이거나 다르다 | 식 대 구현 불변식 시험(kmccleary tests/test_selfmod_dgd_linear.py 같은 형) |
| 3 | 학습 절차까지 | 목적, 안쪽·바깥쪽 갱신, 자료 종류, 단계 순서까지 논문을 따른다. 규모(모델 크기, token 수)는 줄일 수 있으며 별도로 적는다 | 학습 곡선과 절제의 방향 |

- 별도 속성(수준과 섞지 않는다): base = from-scratch 또는 pretrained-retrofit(모델 id). fn = 함수 보존(exact / first-segment / approx / none). grad = outer 손실이 inner 갱신을 통과하는지(second-order / first-order / stopgrad-write). code = own / read-ref / copied(MIT, Apache-2.0). scale = 모델 크기와 학습 token을 논문 값 대비 비율로.
- 어느 수준이어도 논문 성능을 재현했다고 쓰지 않는다. 수준 3이어도 규모가 줄면 「논문 규모 재현 아님」을 붙인다.

### B7-3. 구성요소별 수준표와 원문 근거 [제안; 근거 칸은 저자 보고 위치]

| 구성요소 | 수준 1 | 수준 2 | 수준 3 | 원문 근거 |
|---|---|---|---|---|
| 연상 기억 모듈(NMM) | k/v/q 투영 + MLP 기억 + 읽기 y = M\*(q). 쓰기는 momentum·decay 없는 SGD(TTT식) 등 | Titans의 손실 Eq 12, momentum Eq 10, forgetting Eq 13–14, chunk 병렬 Eq 16–18(또는 Titan-Llama의 chunk 쓰기) | M_0, eta·theta·alpha 투영, lambda 게이트를 LM 손실로 outer 학습. Titan-Llama의 3단계(사전학습, SFT, task SFT)와 같은 순서 | Titans §3, §4; Titan-Llama §3.2, A.1; 코드 configs |
| CMS 수준 | 기존 FFN을 가장 느린 수준으로 두고 빠른 수준을 residual low-rank 가지로 추가(docs/05 §5 F_CMS). 주기는 고정, 갱신 신호는 임의 | HOPE Eq 70–71: chunk 합 갱신, C^(l) = max C / f_l, f(.) = LM 손실 gradient | pretrained MLP 초기화(§7.3) + 계속 사전학습 + 수준 수·빈도 탐색(Fig 7) | HOPE §7.1, §7.3, §9.1 |
| 자기 수정 Titans | 투영 일부를 기억으로 바꾼다(Eq 79) 또는 고정 투영 | Eq 84–88(자기 생성 값, DGD + weight decay)과 chunk 갱신 Eq 90 | 처음부터 학습(760M/30B 규모, Table 2) | HOPE §8 |
| Knowledge Seeding | 느린 block에 low-rank expert 추가, 사전 할당 mask, sender expert 리셋(§3.2) | compute-consolidate-update + GKD형 on-policy 증류 목적(RL 없음) | LTI 보상(Eq 3, 4)과 L_KS를 RL로 최적화 | Sleep §3.2~§3.3 |
| Dreaming | context에서 dream 생성(+ random expert) | 생성 + gradient 중요도 선택 + dream별 LoRA SFT + 보상(Eq 5) 계산 | ReST^EM으로 생성 정책을 RL 최적화(SEAL 방식) | Sleep §3.4, SEAL §3~§4 |

### B7-4. 이름을 붙이는 규칙(D-58의 재료) [제안]

- 「HOPE」: 자기 수정 >= 1 그리고 CMS >= 2일 때만 쓴다. 이 논문의 Hope 정의가 자기 수정 Titans + CMS(Eq 97)이기 때문이다.
- 자기 수정 = 0이고 CMS >= 1이며 attention을 유지하면 「Hope-Attention형」이라 부른다. 논문이 이름 붙인 변형(§8.3)이고 pretrained 실험(B3)이 이것이다.
- NMM >= 1이고 자기 수정 = 0이면 「Titan-Llama형 NMM」이라 적는다.
- 「Sleep」: KS >= 2 그리고 Dreaming >= 1일 때 쓴다. Dreaming을 뺀 구성은 「Sleep[KS 증류만]」으로 적는다. 단 논문 자신이 Table 1~2의 수학 추론에서 공고화만 돌린 것을 「Sleep」이라 부르므로(§4.1 「only memory consolidation」) 이름만으로 구분되지 않는다. Table 3의 「removing Dreaming」 행이 36점대로 떨어지는 것이 Dreaming이 핵심 효과라는 근거다.
- 표기 예: 「HOPE{NMM:2, CMS:1, SM:0} + Sleep{KS:2, DR:0} | base=SmolLM2-135M-Instruct | fn=first-segment | grad=second-order | scale=Titan-Llama 대비 token 1/10」. 이 예의 값은 B8의 제안이며 정해진 것이 아니다.

### B7-5. P1의 현실적 목표 [제안, 근거는 위 표]

| 구성요소 | 목표 수준 | 이유 |
|---|---|---|
| NMM | 2~3 | 식과 설정이 모두 있고 읽을 코드가 있다(Titan-Llama, MIT). 소형 기반의 outer 학습은 규모가 작아 수준 3을 「규모 축소」 표기와 함께 시도할 수 있다 |
| CMS | 1, 가능하면 2 | HOPE에 수준 수·주기 값이 없다. LM 손실 기반 갱신은 투입 token당 backward가 필요해 비용이 크다(B8-5) |
| 자기 수정 | 0 | pretrained 위에서 검증된 적이 없다(B3). 처음부터 학습한 소형 참조 구현을 따로 두는 것이 아니라면 「없음」으로 적는다 |
| KS | 2 | RL 없이 증류만으로 구현할 수 있다. 정직한 이름은 「Sleep[KS 증류만]」 |
| Dreaming | 0 또는 1 | SEAL의 round가 750 inner loop(7B에서 약 6시간)로 크다. 첫 pilot에서는 없음 |

## B8. 소형 기반(135M~360M, 30층 안팎)에 옮길 때의 구체안 [제안]

원칙: 논문·코드에 근거가 있는 값은 「근거」 칸에 위치를 적었다. 근거가 없는 것은 「제안」이라 적었다. 아래 수치는 어림이며 실행 결과가 아니다. 어림은 산술 스크립트로 검산했다(torch 없이).

### B8-1. 기반의 공개 config(HF config.json, 읽기만)

| 모델 | d | 층 L | query head H_q | KV head H_kv | head_dim d_h | d_ff | vocab V | config의 max_position_embeddings | 총 파라미터(어림) |
|---|---|---|---|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | 576 | 30 | 9 | 3 | 64 | 1536 | 49,152 | 8,192 | 134.5M |
| SmolLM2-360M-Instruct | 960 | 32 | 15 | 5 | 64 | 2560 | 49,152 | 8,192 | 361.8M |
| SmolLM2-1.7B-Instruct | 2048 | 24 | 32 | 32 | 64 | 8192 | 49,152 | 8,192 | 1711.4M |
| Qwen3-0.6B | 1024 | 28 | 16 | 8 | 128 | 3072 | 151,936 | 40,960 | 596.0M |

- 총 파라미터는 층당 attention(q: d x H_q d_h, k·v: d x H_kv d_h, o: H_q d_h x d)과 SwiGLU MLP(3 d d_ff), 정규화 2d, 임베딩 V d(입출력 공유)로 합산했다. 이름의 규모(135M, 360M, 1.7B, 0.6B)와 맞는다.
- SmolLM2는 head_dim이 64라서 Titan-Llama의 NMM(64x64 행렬)을 그대로 쓸 수 있다. Qwen3은 head_dim 128이라 NMM이 4배 커진다.
- context 한도 W는 config 값이다. 실제 학습 길이와 쓸 수 있는 길이는 다른 조사(base-env-compute.md) 몫이다.

### B8-2. 어느 층에 무엇을 몇 개 붙일까

| 구성요소 | 위치·개수 | 근거 |
|---|---|---|
| NMM | SmolLM2-135M(30층)에서 층 0\~3(4개). 비교 대안 층 0\~7 | 논문 근거: Titan-Llama는 16층 중 0~3을 변환(설정 neural_memory_layers). 층 위치를 바꾼 절제는 없다(명시 없음). 135M의 4개는 비율이 13%로 Titan-Llama의 25%보다 낮아 대안을 둔다 [제안] |
| NMM 구조 | KV head마다 1개(135M에서 3개), 3층 64x64 행렬, 편향 없음, GELU, query head가 KV head 기억을 공유(135M에서 9개 query가 3개 기억) | 코드 근거: Titan-Llama 설정과 MemoryMLP |
| segment와 chunk | segment = chunk = 256 또는 512. 학습 sequence는 segment의 8배 이상 | 논문 근거: 512, 1024, 2048(§4.4). 256은 제안. 학습 길이 16K는 segment의 32배(Titan-Llama) |
| lambda 게이트 | 전체 투영(d x d)은 135M에서 층당 332,352개로 NMM(36,864)의 9배다. 저랭크(r=16) 대안은 층당 19,008개 | 논문·코드 근거: 전체 투영(history_mix_proj). 저랭크는 제안 |
| CMS 가지 | 가장 느린 수준 = 기존 FFN(고정). 빠른 수준 2개를 FFN 출력에 더하는 low-rank residual 가지(A_j: r x d, B_j: d x r, r=32), 주기 C_1=16, C_2=128 token, 층 6개 | docs/05 F_CMS(프로젝트 proposal). 수준 수·주기·층 선택은 제안. HOPE에는 값이 없다. 주기 후보는 kmccleary pilot(1/4/32/128, 구현자 설정)에서 따왔다 |
| KS expert | 가장 느린 수준 쪽 층에 low-rank expert 5개를 사전 할당(마스크), d_low = 64 | Sleep 부록 B의 「차원 64 MLP block 5개」를 이렇게 읽은 것 [제안: 해석]. 135M에서 d_low = 64는 d의 약 1/9 |
| Sleep 시점 | 가장 느린 수준 chunk의 배수 | 논문 근거: Sleep §3.2 |

### B8-3. 추가 파라미터 수의 어림(계산식과 값) [어림]

- 층당 NMM = H_kv x depth x d_h^2 (depth = 3, 편향 없음).
- 층당 gate 투영 = 3 x ( (H_kv d_h) x H_kv + H_kv ) (학습률, momentum, decay).
- 층당 lambda = d x (H_q d_h) + (H_q d_h) (전체) 또는 d r + r (H_q d_h) + (H_q d_h) (저랭크, r = 16).
- CMS 가지 1개 = 2 d r (r = 32).

| 모델 | NMM/층 | gate/층 | lambda 전체/층 | lambda 저랭크/층 | 4층 합(전체) | 4층 합(저랭크) | NMM만 4층 | CMS 가지 2수준 x 6층 |
|---|---|---|---|---|---|---|---|---|
| SmolLM2-135M | 36,864 | 1,737 | 332,352 | 19,008 | 1,483,812 (1.10%) | 230,436 (0.17%) | 147,456 (0.11%) | 442,368 (0.33%) |
| SmolLM2-360M | 61,440 | 4,815 | 922,560 | 31,680 | 3,955,260 (1.09%) | 391,740 (0.11%) | 245,760 (0.07%) | 737,280 (0.20%) |
| SmolLM2-1.7B | 393,216 | 196,704 | 4,196,352 | 67,584 | 19,145,088 (1.12%) | 2,630,016 (0.15%) | 1,572,864 (0.09%) | 1,572,864 (0.09%) |
| Qwen3-0.6B | 393,216 | 24,600 | 2,099,200 | 51,200 | 10,068,064 (1.69%) | 1,876,064 (0.31%) | 1,572,864 (0.26%) | 786,432 (0.13%) |
| (검산) Llama-3.2-1B | 98,304 | 12,312 | 4,196,352 | 67,584 | 17,227,872 (1.39%) | 712,800 | 393,216 | |

- 마지막 행은 이 식으로 Titan-Llama의 논문 값 17.23M(= 17,227,872)을 다시 얻는다는 검산이다. Llama-3.2-1B의 d=2048, H_q=32, H_kv=8, d_h=64는 코드의 합산이 17.23M과 일치하는 것으로 교차 확인했다(vocab과 d_ff는 이 합과 무관).
- KS expert(d_low = 64, 5개)는 SmolLM2-135M에서 한 층당 5 x 2 x 576 x 64 = 368,640개다. sleep을 적용하는 층 수를 곱한다. active 파라미터는 활성화 전까지 0이다(Sleep §3.3의 mask 구현).
- 표의 퍼센트는 기반 총 파라미터 대비다.

### B8-4. 함수 보존 초기화 방법 [제안; 근거는 코드·docs]

| 대상 | 방법 | 보존의 범위 | 근거 |
|---|---|---|---|
| NMM 읽기(Titan-Llama 방식) | 읽기·lambda를 첫 chunk에서 0으로 마스크, lambda 초기 0.05, NMM identity 초기화, 변환 층의 attention을 segmented로 | 첫 segment 안에서만 정확. 그 뒤는 근사 | 코드(B5-2) |
| NMM 읽기(전 구간 보존용 구성) | 변환 층의 attention을 기반 그대로(길이 W 안 full attention) 두고 기억 읽기를 게이트 g = sigmoid(b)로 더한다. b = -10이면 g 약 4.5e-5 | 허용오차(약 5e-5 x &#124;읽기&#124;) 안에서 전 구간 보존 | to_learned_v_mix의 초기화 값(-10)을 따른 것 [제안] |
| CMS 가지 | B_j = 0 | 정확 | docs/05 §5(제안) |
| KS expert | B = 0(LoRA 방식) | 정확 | 논문은 expert 초기화를 쓰지 않았다(명시 없음) [제안] |

- 주의: TR-1B에서 D가 W를 넘으면 기반의 attention을 segmented로 바꿔야 하므로 「전 구간 보존 구성」과 「시험용 구성」을 따로 둔다. docs/09 P1-T05 (i)의 함수 보존 검사는 앞의 구성에서만 허용오차 안의 동일을 요구할 수 있다.
- 3개의 gate 투영(eta, theta, alpha)의 초기화: Titan-Llama 코드에는 init_\*\_bias 인자가 있으나 설정에서 쓰지 않는다. 초기 학습률은 기본 선형 초기화에서 나온다(명시 없음).

### B8-5. test time 갱신 한 번의 계산량 어림(기반 forward 대비) [어림]

정의: token당 FLOPs. 기반 forward = 2 x 총 파라미터(attention 점수 항 제외). 층 forward = 2 x 층당 파라미터. NMM 읽기 = H_q x 2 x depth x d_h^2. NMM 쓰기 = H_kv x 6 x depth x d_h^2(forward 2 + backward 4, backward = 2 x forward 가정). lambda = 2 d (H_q d_h).

| 모델 | 기반 forward | NMM 읽기/층 | NMM 쓰기/층 | lambda/층 | 층 forward | 4층 NMM(읽기+쓰기) | 4층 전체(+lambda) |
|---|---|---|---|---|---|---|---|
| SmolLM2-135M | 269.0M | 221K | 221K | 664K | 7.08M | 1.77M (0.66%) | 4.42M (1.64%) |
| SmolLM2-360M | 723.6M | 369K | 369K | 1,843K | 19.66M | 2.95M (0.41%) | 10.32M (1.43%) |
| SmolLM2-1.7B | 3,422.8M | 786K | 2,359K | 8,389K | 134.2M | 12.58M (0.37%) | 46.14M (1.35%) |

- NMM 쓰기 한 번(chunk 한 개)의 비용 = chunk 길이 x 층 수 x 쓰기/층. 135M, 4층에서 기반이 같은 chunk를 forward하는 비용의 약 0.33%다. 읽기를 더하면 약 0.66%다.
- FLOPs는 이 기억 경로가 작다는 것만 보인다. 실제 지연은 작은 matmul과 kernel launch가 지배할 수 있어 실측이 필요하다(Titan-Llama는 CUDA graph로 decode를 최적화했다, 부록 B).
- CMS 수준 갱신을 HOPE처럼 LM 손실 gradient로 하면 투입한 token마다 backward가 필요하다. backward = 2 x forward로 보면 투입 구간이 기반 forward의 약 3배(forward 1 + backward 2)다. 주기를 길게 해도 gradient는 같은 chunk의 token에서 모으므로 이 배수는 크게 줄지 않는다. kmccleary의 teach signal도 층별 delta를 autograd로 얻는다(B6-2). 지역 손실로 바꾸면 비용이 NMM 수준으로 내려가지만 HOPE의 정의와 달라 CMS 수준 1(구조만)로 표기해야 한다.
- Sleep 한 번(KS) = teacher의 생성 + student의 forward·backward. 증류 data 크기 N_D, 길이, on-policy 비율은 논문에 없어(명시 없음) 식으로만 둔다: 비용 = N_D x (생성 비용 + 약 3 x forward) + 기억 확장에 따른 student 추가분. Dreaming은 dream m개 x LoRA SFT가 추가된다. SEAL 보고값: round 750 inner loop, 7B, 2xH100 약 6시간. 모델 크기에 비례해 줄인다는 근거는 없다.

### B8-6. 바깥 loop 학습에서 필요한 것 [제안]

1. 학습 가능한 파라미터: NMM 초기 가중치, gate 투영, lambda 투영(또는 저랭크), (CMS 가지 A_j, B_j). 135M 기준 약 0.2M~1.5M(B8-3 표). backbone은 frozen(Titan-Llama와 같음).
2. 자료: 학습 sequence가 segment보다 훨씬 길어야 한다(Titan-Llama는 16K, segment의 32배). 평가 세계와 분리된 train world 생성기(docs/09 P1-T09)를 쓰면 Titan-Llama의 FineWeb 단계가 없어도 되지만, 그러면 P0의 평가 분포와 같은 분포로 학습한 것이라 「일반화」 문구에 상한이 걸린다.
3. 손실: next-token. 증류 손실은 Titan-Llama가 시도 후 포기했다(§4.1).
4. 규모 어림: token당 약 4 x N FLOPs(frozen이어도 activation gradient 필요, 가정)로 보면 135M(N = 1.345e8)에서 1e8 token은 5.4e16 FLOPs, 1e9 token은 5.4e17 FLOPs다. 장치별 처리량은 다른 조사(base-env-compute.md)의 측정값으로 나눈다. Titan-Llama의 총 token은 1.54e9다.
5. 메모리: 설정의 detach_inner_grads=false는 chunk 수만큼 inner 그래프를 유지한다(16K sequence, segment 512이면 chunk 32개). 12GB GPU에서 되는지는 측정이 필요하다(P1-T04 spike의 항목).
6. optimizer: FP32 master weights AdamW. NM 그룹 lr 5e-4에서 1e-5로 cosine(Titan-Llama 코드의 1B 기준 값. 소형에서 재탐색 필요). weight decay 0.01, betas (0.9, 0.95), grad clip 10.
7. 검사(docs/05 §6의 trainable-name 규칙과 연결): (a) 게이트 0 구성에서 기반과 출력 일치. (b) 첫 segment 일치. (c) 쓰기가 가중치를 실제로 바꾼다. (d) outer gradient가 W_0, eta, theta, alpha 투영, lambda에 닿는다. (e) 추가 모듈이 freeze되지 않는다. (f) 상태 reset 경로가 의도대로(generate는 항상 reset).

### B8-7. 이 절에서 논문·코드 근거가 없는 것(제안만)

- 135M에서 NMM 층 4개 또는 8개, CMS 수준 2개와 주기 16·128, 층 6개, KS expert 5개 x d_low 64를 소형 기반에 그대로 적용하는 것, 게이트 b = -10 구성, 저랭크 lambda, 1e8~1e9 token 규모. 모두 spike(P1-T04, T05)로 측정해야 한다.
- 특히 「NMM·CMS가 소형 기반에서 회수 과제에 실제로 듣는다」는 어떤 논문도 보이지 않았다. Titan-Llama의 가장 가까운 증거(B5-7)는 낮은 값이다.

## B9. 불일치 목록

### B9-A. 원문 사이와 원문 안의 불일치

| 번호 | 내용 | 위치 |
|---|---|---|
| B9-1 | HOPE에 판본이 둘 있다. NeurIPS 본문판(23쪽 사본, PDF 수정일 2025-10-24)은 DGD가 Eq 28–29, CMS가 Eq 30–31이고 Table 1이 340M·760M·1.3B다. arXiv v1(2025-12-31)은 DGD Eq 56–57, CMS Eq 70–71이고 LM이 760M·1.3B뿐이다. HOPE 수치가 다르다: 760M Wiki ppl 20.53 대 18.68, LMB ppl 20.47 대 20.07, avg 52.26 대 52.28. 1.3B 15.11 대 14.39, 11.63 대 10.08, avg 57.23 대 58.04. 340M(26.05, 29.38, avg 46.90)은 arXiv v1에 없다. baseline도 다르다: 760M Transformer++ 25.21/27.64/avg 48.69(본문판, Titans 논문과 같음) 대 24.18/24.27/avg 50.11(arXiv v1). Titans(LMM) 760M 20.04/21.96/51.56 대 20.08/21.52/51.68. 본문판은 실험 설정을 「Appendix G」에 넘기지만 그 부록은 사본에 없고 arXiv v1의 부록은 A~C뿐이다. 커뮤니티의 A82(Ray0907)가 인용하는 Eq 28–31은 본문판 번호이고 kmccleary의 Eq 83–93은 arXiv v1 번호다 | HOPE 두 판본; A82 README; kmccleary docs |
| B9-2 | HOPE 내부 정의: Definition 2는 단위 시간을 「한 데이터 점에 대한 갱신 한 step」으로 두어 f <= 1이다. §7.1과 §8.2는 C^(l) = max C / f_l, f = L / C로 f >= 1이다(가장 느린 것이 단위). Sleep Definition 1은 후자와 같다. 수준 번호: Definition 3은 높은 level일수록 낮은 빈도인데 Eq 73은 「C^(1)이 가장 낮은 빈도 수준의 context 길이」, Eq 70과 Fig 5는 MLP^(f_1)이 앞(가장 높은 빈도)이다. Eq 71과 Sleep Eq 2의 합 범위 t = i - C..i는 C+1개 항이다 | HOPE §3.2, §7.1, §8.2, Eq 70–73; Sleep §2.2 |
| B9-3 | HOPE 내부 식·표: (1) Eq 88에 momentum 항이 없는데 Table 6에 「w/o Momentum」 절제가 있다. (2) Eq 83·85에 M_q가 있으나 §8.1은 「q_t = x_t W_q만 non-adaptive」라 쓴다. Table 6 「w/o inner-projection q」는 ppl 12.19로 Hope의 12.24보다 낮고 acc만 57.4로 낮다. 본문은 「모든 구성요소가 기여하며 ppl과 또는 acc를 해친다」고 써서 모순은 아니지만 q 투영의 기여가 ppl에서는 보이지 않는다. (3) 부록 C Eq 113은 근접 항을 1/(2 eta_t)로 쓰고 Eq 114는 eta_t로 써서 Eq 57의 eta' = eta/(1+eta)와 eta의 방향이 반대다. (4) Eq 88에 DGD 항과 L2 gradient 항이 함께 있어 delta 보정이 이중인지 모호하다. (5) Table 6의 Hope acc 58.1은 Table 2의 1.3B avg 58.04와 0.06 다르다(ppl 12.24는 (14.39 + 10.08) / 2로 맞는다) | HOPE Eq 57, 83, 85, 88, 113–121, Table 2, Table 6 |
| B9-4 | HOPE 본문과 표·그림: (1) CTNL과 BABILong의 결과를 본문이 「Table 1」(HTML 변환본)/「Table 8·9」(PDF)로 가리키지만 실제는 Figure 8·9다. §9.6은 「Table 8 and Figure 7」로 적는다. (2) §9.2는 「모든 과제와 난이도에서 최고」라 쓰나 Table 1에서 S-NIAH-2 4K는 Titans 99.6 > Hope 99.2, S-NIAH-3 4K는 Titans 74.2 > Hope 73.2다. (3) Fig 7 해설: 「가장 낮은 빈도가 높을수록 성능이 낮다」와 「가장 낮은 빈도 기억이 가장 지속적」은 그림의 범례(512가 최고, 8K가 최저)와 값의 단위(주기인지 빈도인지)에 따라 읽기가 갈린다. (4) Banking77 크기: HOPE 「3083」, Sleep 부록 「13,083」. (5) §9.1이 pretrained 실험을 「Hope」라 부르나 §9.2 첫 문장이 Hope-Attention이라고 바로잡는다 | HOPE §9.1, §9.2, §9.6, Table 1; Sleep 부록 B.1 |
| B9-5 | Titans: Eq 17의 key·value가 모두 x_t로 적혀 Eq 11–12의 k_t = x_t W_K, v_t = x_t W_V와 다르다. 부록 C Eq 32는 우변에 M_t(좌변과 같은 첨자)를 쓰고 Eq 33은 k^T k의 순서가 Eq 12와 맞지 않는다. Table 1 760M MAL의 SIQA 30.98은 340M 38.14, 400M 38.92와 동떨어진다 | Titans Eq 17, 32, 33, Table 1 |
| B9-6 | alpha의 방향과 부호: Titans Eq 13은 (1 - alpha_t) M_{t-1} + S_t. HOPE Eq 88은 M(alpha_t I - ...)로 alpha_t가 유지 비율. MIRAS Table 1의 Titans 행은 alpha_t M_{t-1} - S_t(부호와 방향이 모두 다름). Titan-Llama 논문은 (1 - alpha_c) M_{c-1} + S_c. Titan-Llama 코드는 (1 - decay) W_{t-1} + decay W_slow + S_t. 구현에서 하나로 통일해 적어야 한다 | 각 논문, B5-5 |
| B9-7 | Sleep 내부: (1) Fig 3 범례는 Sleep 막대가 가장 높은데 본문은 「Hope performs best」라 쓴다(Hope 막대는 HOPE 논문 값과 같아 보인다). (2) BABILong 본문은 RMT·ARMT·Titans와의 비교를 서술하나 Fig 6 범례는 Llama3+RAG, Llama3.1-8B-Instruct, GPT-4, Llama+Sleep이다. (3) Table 1(절제)의 캡션이 Table 2와 같고 본문은 절제 결과를 「Figure 6」(HTML) 또는 「Figure 1」(PDF)로 가리킨다. (4) 「L_KS」는 보상 - divergence 꼴이라 최대화 대상인데 이름이 loss다. (5) KS 목적식과 GKD 식에 번호가 없다. (6) Fig 3~6의 「Hope」가 Hope-Attention인지 자기 수정 Hope인지 명시 없음 | Sleep §3.3, §4, Table 1, Fig 3, Fig 6 |
| B9-8 | Sleep 대 SEAL: Table 3의 Base 31.9는 SEAL 보고 32.7과 다르다. SEAL 행 46.7(n=1), 43.2(n=200)는 SEAL 원 논문의 47.0, 58.2와 다르다(CPT n=200에서 15점 차). Table 4의 TTT 10은 SEAL 논문의 「TTT + Self-Edit(RL 없음)」 20과 다르다. Sleep은 SEAL의 모델·parameter를 따랐다고 쓰나 재실행 여부와 모델 이름은 명시 없음이다 | Sleep Table 3, 4; SEAL Table 1, 2 |
| B9-9 | Titan-Llama 논문 대 코드: (1) lambda 게이트 입력이 논문은 RMSNorm(q), 코드는 context = 층 입력 정규화 hidden(history_mix_proj(context)). (2) 쓰기 식의 decay가 논문은 0으로 붕괴, 코드는 학습된 초기 가중치 W_slow로 붕괴. (3) 17.23M의 97%가 lambda 게이트 투영이라 「NMM의 17.23M」이 아니다. (4) 주 설정은 4개 층인데 §4.3·Fig 4는 「five converted layers」로 prefill 이득을 말한다. (5) 논문의 「batch 64」는 seg512 설정이고 seg1024·seg2048 설정은 batch 32에 NM lr 1e-3이다. (6) 설정 이름 neural_mem_momentum, neural_mem_weight_decay는 inner momentum·decay가 아니라 NM 파라미터 그룹의 AdamW beta1과 weight decay다. (7) detach_inner_grads의 클래스 기본은 true인데 학습 설정은 false, neural_memory_inner_learning_rate는 클래스 기본 0.0025인데 설정은 1.0이다. (8) 초록의 23.87·14.50에 대응하는 본문 표가 없다. (9) 설정 json의 vocab_size, intermediate_size, num_key_value_heads(32)는 from_pretrained_llama가 백본 config로 덮는 자리 표시 값이다. (10) 사전학습 단계의 데이터 이름 「longalign_fineweb_pretrain」은 LongAlign과 FineWeb의 혼합을 가리키는 듯하나 논문 A.1은 FineWeb만 적는다(혼합 비율 명시 없음) | Titan-Llama §3.2, §4.3, A.2, 초록; 코드 |
| B9-10 | 같은 저자의 baseline 수치가 논문마다 다르다: Titans Table 1 대 HOPE Table 2의 Transformer++ 760M(25.21 대 24.18). B9-1과 같은 원인으로 보이나 원인은 명시 없음 | Titans Table 1; HOPE Table 2 |

### B9-B. 원문과 materials.md §2의 불일치(2026-12-02 조사 대 이번 본문 정독)

| 번호 | materials.md의 서술 | 이번 확인 |
|---|---|---|
| B9-11 | HOPE 「340M 모델은 읽은 구간에 없음(미확인)」 | arXiv v1 본문 전체에 없다. NeurIPS 본문판에는 있다(B9-1) |
| B9-12 | 「자기 수정 갱신식(§8.1) 내용은 읽지 못함. 커뮤니티가 delta rule 식 인용(Ray0907)」 | 읽었다: Eq 83–93. Ray0907의 Eq 28–29는 다른 판본의 번호다(B9-1) |
| B9-13 | 「CMS chunk 크기 값은 읽은 구간에 없음」 | 전체에도 없다(명시 없음). 도식 값(Fig 5)과 Fig 7의 Lowest Freq 512/2K/8K만 있다 |
| B9-14 | 「pretrained 위에 얹는 절차는 §7.3이 가장 직접적인 근거. 세부 미확인」 | 세부가 원문에 없다. 확인된 것은 pretrained 실험이 Hope-Attention(CMS만)이라는 점과 {MLP_pretrained_i}의 정체가 모호하다는 점이다(B3) |
| B9-15 | Sleep 「판본 간 차이는 미확인」 | 확인: B4-10(절차 서술, 저자, 기여 항목만 변경, 값 불변) |
| B9-16 | Sleep 「backbone을 multi-level block으로 바꾸는 절차를 읽은 구간에서 밝히지 않았다」 | 본문 전체를 읽고도 명시 없음. 확정 |
| B9-17 | Sleep 「Table 3 ... 값」, 「Table 5의 하이퍼파라미터」, 「효율 4.3·3.6·4.8배」, 「5 MLP blocks dim 64」, 「ARC dream 60/45」 | 모두 일치. 추가로: Table 5는 수학 추론 비교용이다(B4-6) |
| B9-18 | WRL-3 「Dreaming: SEAL 기반 RL 루프. 비용 큼」 | 비용 수치를 SEAL에서 확인: round당 750 inner loop, 7B, 2xH100 약 6시간(B4-11) |
| B9-19 | materials §2.4: Sleep의 low-rank expert는 context 키 store가 아니다 | 일치(B4-2) |
| B9-20 | A79 「Sleep 구현 없음, 다중 GPU online update 미지원」 | 일치(B6-2). 추가: 쓰기는 기본 stop-grad, 논문 판본 pin 파일이 공개 저장소에 없음 |

### B9-C. 이 저장소의 문서와 원문의 읽기 차이

| 번호 | 문서의 서술 | 원문 확인 |
|---|---|---|
| B9-21 | docs/05 §1 CMS 행: 「학습률 eta_t와 decay alpha_t는 입력으로부터 생성되며(Eq. 79–97)」 | Eq 79–97은 자기 수정 Titans의 것이다. CMS 수준의 eta^(l)\_t가 입력에서 생성되는지는 명시 없음 |
| B9-22 | docs/20 §6.2: HOPE에 이미 있는 것 = 「추론 중에 갱신되는 기억 weight」 | 자기 수정 Titans에는 맞다. CMS 수준을 추론 시점에 갱신해 평가했는지는 명시 없음(§9.1은 15B token 계속 사전학습 뒤 평가) |
| B9-23 | docs/09 P1-T05: 「CMS level(함수 보존 초기화 B_j = 0)」 | B_j = 0은 docs/05의 제안이며 HOPE §7.3의 방식(pretrained MLP를 수준의 초기 상태로)이 아니다. docs/05 §5 마지막 문단이 이미 같은 구분을 한다. 결과 태그에 「CMS: F_CMS(B_j = 0)」로 적어야 한다 |
| B9-24 | docs/09 P1-T17: 「Sleep의 단계와 자료·주기·예산」 | 단계(compute-consolidate-update, Dreaming)와 주기(chunk 배수)는 있다. 증류 자료 D의 크기·예산은 명시 없음 |
| B9-25 | docs/05 §6의 Titan-Llama 접점 5개 | 코드와 모두 일치(B5-9). 추가: 코드에 Titan-Llama 고유 시험이 없다 |
| B9-26 | docs/05 서두의 USER 최종 방향(sequence layer를 Titan-Llama 계열로 점진 전환)과 §1의 「전 층 전환은 가정하지 않는다」 | §1의 단서가 옳다. Titan-Llama의 본 설정은 처음 4개 층만이고, 뒤 층까지 local로 제한한 변형(부록 C.1)에서는 회수 성능이 낮다(B5-7). 점진 전환의 각 단계에서 이 값을 다시 재야 한다 |

## 새 참고문헌

| 가칭 | 제목 | 저자·날짜 | URL | 코드 URL | 확인 수준 | 한 줄 요약 |
|---|---|---|---|---|---|---|
| A02 | Nested Learning: The Illusion of Deep Learning Architectures, NeurIPS 본문판(23쪽 사본) | Behrouz, Razaviyayn, Zhong, Mirrokni. PDF 수정일 2025-10-24 | https://github.com/kmccleary3301/nested_learning/blob/56463f3853552f17791bc10a40c534864724d614/google_papers/Nested_Learning.pdf | 해당 없음 | 본문 일부(Table 1, 식 28–31) | arXiv v1과 식 번호와 HOPE 수치가 다르다. 340M 행이 있다. 부록은 사본에 없다 |
| A98 | sarahpannn/titans-pytorch의 overhaul, debug_evals 분기 | 2026-04-02, 2025-12-08 마지막 commit | https://github.com/sarahpannn/titans-pytorch/tree/overhaul | 같음 | 커밋 목록·diff 요약만 | A04 pin(main)과 다른 연구 분기 |
| A96 | SmolLM2-135M·360M·1.7B-Instruct, Qwen3-0.6B의 config.json | 공개 | https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/blob/main/config.json (360M, 1.7B는 같은 경로) | 해당 없음 | 공개 페이지 | B8의 구조 값(d, 층, head, d_ff) 출처 |
| A99 | On-Policy Distillation of Language Models: Learning from Self-Generated Mistakes (GKD) | Agarwal et al., 2023-06-23 | https://arxiv.org/abs/2306.13649 | 확인 안 함 | 초록 페이지(제목·날짜만). 읽지 않음 | Sleep KS 증류 목적의 출처 |
| A100 | Beyond Human Data: Scaling Self-Training for Problem-Solving with Language Models (ReST^EM) | Singh et al., 2023-12-11 | https://arxiv.org/abs/2312.06585 | 확인 안 함 | 초록 페이지(제목·날짜만). 읽지 않음 | Sleep Dreaming과 SEAL의 RL 최적화 |

- catalog 갱신 제안(저장소 수정은 하지 않았다): A45(SEAL) metadata-checked -> 본문 일부(§3.2, §4, 부록 A·B). A31(MIRAS) 본문 일부. A04-CODE note에 「pin = 2026-12-03 기준 main HEAD」. A02에 판본 둘(NeurIPS 본문판, arXiv v1)의 존재. A03에 v1-v2 차이.

## B10. 초매개변수 총람(표에 있거나 설정에 있는 값만)

| 대상 | 값 | 출처와 확인 수준 |
|---|---|---|
| Titans 학습 | AdamW lr 4e-4 cosine, batch 0.5M token, weight decay 0.1, 길이 4K, vocab 32K, 170M~400M은 15B token, 760M은 30B token | Titans §5.1, 본문 전체 |
| Titans 기억 | 깊이 L_M = 1~4 비교. 폭, segment 크기, N_p, conv 커널은 명시 없음 | Titans §3.1, §5.5 |
| HOPE 구조 | memory = 2층 MLP + residual. 지역 conv window 4. q·k l2 정규화. chunk 크기 두 값(memory용, 나머지용)과 CMS 수준 수·주기는 명시 없음 | HOPE §8.1~§8.3 |
| HOPE 학습 | LM 760M/30B, 1.3B/100B, AdamW(lr 명시 없음). pretrained 실험은 15B token 계속 사전학습 | HOPE §9 |
| Sleep 수학 추론 | lr 5e-6, effective batch 32, step 100(SFT·Sleep)/500(GRPO), LoRA r 64, alpha 128 | Sleep 부록 Table 5 |
| Sleep 용량 | 「차원 64 MLP block 5개」, active 파라미터 불변 | Sleep 부록 B |
| Sleep Dreaming | ARC: 과제당 dream 60 생성, 45 기각, test 5. 지식 주입: passage당 dream 5, 질문 974개 | Sleep 부록 B.3, §4.1 |
| SEAL(Dreaming의 바탕) | 지식 주입 Qwen2.5-7B, ReST^EM 2 round, round당 50 context x 5 self-edit x 3 seed, RL SFT batch 10, 2 epoch, lr 3e-4, LoRA 64/128. ARC Llama-3.2-1B, 15 self-edit/과제 | SEAL 부록 A·B, 본문 일부 |
| Titan-Llama NMM | KV head당 1개, 3층 64x64 GELU, 편향 없음, 층 0~3, segment·chunk 512, 쓰기 batch 1024 token | A.2, configs/seg512_pretrain |
| Titan-Llama 초기·inner | lambda 초기 0.05, NMM identity 초기화, inner lr 상한 1.0, gradient softclamp 1.0, momentum·decay는 sigmoid(Linear) | 코드 열람 |
| Titan-Llama outer | AdamW FP32 master, NM lr 5e-4 -> 1e-5 cosine(warmup 10), wd 0.01, betas (0.9, 0.95), grad clip 10. SFT 단계 NM lr 1e-4. token 1.0e9 / 4.19e8 / 1.24e8 | configs |
| kmccleary pilot(구현자 설정) | CMS 주기 1/4/32/128, titan 주기 8, self-mod chunk 8과 64, inner lr 6e-4(titan)·3e-4(cms), outer Muon 2.5e-4 | configs/pilot.yaml, hope/pilot_selfmod.yaml |

## 확인하지 못한 것

1. HOPE의 실험 설정 부록(NeurIPS 본문판이 가리키는 Appendix G). arXiv v1에는 없고 23쪽 사본에도 없다. OpenReview 판은 열람하지 않았다.
2. Sleep의 OpenReview 선공개판(2025-09). 열람하지 않았다. arXiv v1, v2만 읽었다.
3. 논문의 그림 값(HOPE Fig 6\~9, Titan-Llama Fig 3 막대, Sleep Fig 3\~6)은 눈으로 읽은 근사다. 원 표는 어디에도 없다.
4. 코드는 읽기만 했다. Titan-Llama·lucidrains·kmccleary를 실행하지 않았고, 논문 수치를 재현해 보지 않았다. kmccleary hope/block.py(1973줄), training.py(1600줄), memorize.py(382줄)는 구조만 보았다.
5. sarahpannn 포크의 overhaul, debug_evals 분기는 commit 목록과 diff 요약만 보았다.
6. ATLAS, GKD, ReST^EM, LaCT, TTT 본문. 읽지 않았다(B2-7, A99·05).
7. B8의 FLOPs와 파라미터는 산술 어림이다. 지연, 메모리, 12GB GPU 적합 여부는 측정하지 않았다.
8. 「Llama-3B」(HOPE §9.1)가 어느 checkpoint인지, SmolLM2의 실제 학습 길이는 확인하지 못했다.
9. Sleep Table 3의 모델 이름과 SEAL 행이 재실행 값인지(B9-8).
10. A80(smallhours19), A81(obekt), A82(Ray0907), A83, A84, A85, A88: 이번에 다시 읽지 않았다(A82는 README의 식 번호 인용 한 줄만 확인).

## 결정이 필요한 것(결정 후보, 제안)

| 번호 | 질문 | 이 조사의 입장 | 근거 |
|---|---|---|---|
| Q1 | HOPE군의 장거리 경로를 「NMM만」으로 둘 것인가, 일부 층의 full attention을 유지할 것인가 | NMM만이 경로인 설정의 값이 낮다는 증거가 있다(B5-7). 두 구성을 모두 재고 결과 태그에 구분해 적을 것을 제안 | Titan-Llama 부록 C.1 |
| Q2 | 「HOPE」라는 이름의 최소 기준(D-58) | 자기 수정 >= 1 그리고 CMS >= 2일 때만 HOPE. 그 아래는 Hope-Attention형 또는 Titan-Llama형 NMM(B7-4) | HOPE Eq 97, §8.3 |
| Q3 | Sleep에서 Dreaming(RL)을 P1에 넣을 것인가 | 넣지 않고 「Sleep[KS 증류만]」으로 표기. Dreaming은 P2 이후나 선택 | SEAL 비용(B4-11), Table 3 |
| Q4 | outer 학습의 gradient 방식 | Titan-Llama 설정(second-order)과 클래스 기본(first-order 근사)의 차이를 spike에서 비교할 것 | B5-5 |
| Q5 | 코드 재사용 방침 | Titan-Llama(MIT)와 kmccleary(Apache-2.0)는 고지 유지 조건으로 복사를 허용한다. 이 저장소의 정책(읽기 참조만)을 따를지는 계획 작성자 판단 | B5-9, B6-4 |
| Q6 | outer 학습 자료 | P0의 train world 생성기를 쓰면 Titan-Llama식 FineWeb 단계를 생략할 수 있으나 「일반화」 상한이 걸린다 | B8-6 |
| Q7 | 인용할 HOPE 판본 | arXiv v1을 기본으로 하고 NeurIPS 본문판 차이를 각주로 | B9-1 |
| Q8 | alpha의 방향 통일 | 구현 문서에서 「retention 계수」(HOPE식)로 쓸지 「forget 계수」(Titans식)로 쓸지 정해 결과 태그에 적을 것 | B9-6 |

## 참조한 저장소 문서(절대 경로)

- [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) (§2, §5, §6)
- [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) (한눈에 보기, §5 P0·P1, T05·T08·T17·T18)
- [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) (§3~§6)
- [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) (§2)
- [catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv) (A01, A02, A03, A04, A31, A39, A40, A45, A66, A79~A88)
- 이 조사의 작업 기록(읽기용 변환본, 산술 스크립트)은 이 저장소에 두지 않았다. 저장소 파일은 만들거나 고치지 않았다.

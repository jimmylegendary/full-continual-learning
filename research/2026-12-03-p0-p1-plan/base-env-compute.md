# 조사 기록: 소형 기반 모델, 로컬 환경 통제, 메모리와 시간 어림 (2026-12-03)

**상태 라벨:** 이 기록은 2026-12-03의 조사 기록이다. 문헌에서 옮긴 것은 **LITERATURE**(확인 수준을 항목마다 적었다), 설계 제안은 **PROPOSAL**, 수치 어림은 **ESTIMATE**다. 구현, 학습, 실험은 없다(**NOT RUN**). 계획 문서 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)와 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)가 이 기록의 절을 번호로 가리킨다. 색인은 [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md)에 있다.

작성: 2026-12-03. 저장소 파일은 고치지 않았다. 가중치·tokenizer는 내려받지 않았고 노트북에 접속하지 않았다.

표기: [확인 수준] 공개 페이지 / 본문 일부(절) / 코드 열람 / 2차 출처 / 미확인. 「어림」은 내 계산이고 식을 붙였다. 「근거 없는 어림」은 실측 대상이다. 「제안」은 내 의견이다.

## 한눈에 보기

1. 핵심 결론: P0·P1은 추가 금전 비용 없이 host + 노트북 GPU로 돈다. 단, host의 시간이 병목이고 1.7B 기반의 P0 행렬은 host에서 비현실적이다(§E4).
2. 사실 정정: host는 「16코어」가 아니라 8코어 16스레드다(AMD Ryzen 7 255, Zen 4, AVX-512 BF16 있음; lscpu). 물리 코어 8개로 계산해야 한다. host에는 torch·transformers·llama.cpp가 지금 없다(import 실패, PATH에 없음).
3. 노트북은 Windows + WSL2(Ubuntu-24.04), RTX 5070 Ti Laptop 12227MiB, torch 2.9.1+cu128, sm_120이다(Melete 기록 2026-10-09, 아카이브). 연결이 끊기면 WSL이 idle로 내려갈 수 있어 keepalive가 필요하다(§E6).
4. 기반: SmolLM2는 context 한도가 8192이고(config, 논문 §4.6) 도구 호출은 1.7B만 카드가 명시한다(BFCL 27%). 135M·360M에서 agent arm은 「해당 없음」이 기본값이 맞다. 360M은 같은 Llama 구조라 어댑터 비용 없이 쓸 수 있는 1차 대안이다.
5. 신규 후보: Granite-4.0-350M(2025-10, Apache-2.0, 28층 전부 attention, 32K, 한국어 포함, 도구 호출 카드 있음)이 가장 유력하다. Qwen3.5-0.8B는 하이브리드(Gated DeltaNet)라 retrofit 기반으로는 부적합하다.
6. 메모리: 135M·360M은 12GB에서 전체 미세조정도 된다(마이크로 배치 1, checkpointing 사용 시 4.5·8.9GB @8K). 1.7B는 LoRA·모듈 학습만 가능하고 전체 미세조정은 불가다. 긴 문맥(4K 이상)에서는 attention을 SDPA/flash로, logits를 일부 위치에서만 계산해야 한다(그렇지 않으면 logits와 s^2 항이 지배한다).
7. docs/15 §6.8과 같은 크기 범위(±30%)다. 차이는 마이크로 배치 정의다: docs/15의 「16K token/step」을 한 번에 올리면 13GB이지만 2K씩 8번 누적하면 5GB다(§E3-4).
8. 학습 속도(어림): 135M 기반 고정 + 모듈 학습 약 17K token/s(기준), 360M 약 8.5K token/s. 2차 미분 안쪽 갱신은 이의 약 2/3.
9. E8 벽시계(노트북, 135M, 18 run = checkpoint 6 × seed 3): 낮게 약 9시간 / 기준 약 57시간 / 높게 약 650시간(모든 가정을 나쁜 쪽으로 겹친 값). 360M은 약 2배. 기준값은 docs/15의 노트북 대안(약 87시간, seed 5)과 같은 크기다.
10. P0 같은 기반 층 행렬 하나(세계 20 × arm 6 × 질문 40, 분량 3단계)의 host 벽시계(어림): 135M은 llama.cpp 18시간 / HF 56시간, 360M은 44 / 126시간, 1.7B는 172 / 446시간. 1.7B 층은 노트북 GPU에서 돌리는 쪽이 낫다(근거 없는 어림).
11. 재현성: 같은 장치 안에서는 bitwise 재현을 목표로 하고(결정성 설정 + 고정 batch 구성), 장치 사이는 판정 일치율로 약속한다. PyTorch 공식 문서가 CPU-GPU 사이 재현을 보장하지 않는다고 명시한다. 시간은 보조 지표로 두고 호출·token 수를 주 지표로 두는 안은, 시간 비교(e2e)가 CORE-3c의 사용자 지정 값이라 「주 지표 + 같은 장치에서 통제한 시간」으로 가는 것이 타당하다.
12. 가장 큰 불확실성: 노트북 유효 TFLOPS와 module 쓰기 경로의 순차 비용(kappa), 학습 token 규모. 모두 P1-T04 실측 대상이다.
13. 계획 문서가 가져갈 것: §E2의 spike 6항목과 판정표, §E3의 메모리 식과 표, §E5의 manifest 필드, §E6의 운영 절차, §E7의 예산 맞춤 2축(FLOPs + trainable 파라미터), §E10의 run 기록 구조.

## 0. 확인 기록

- 읽은 저장소 문서: docs/20 §2·§5·§6, docs/09 한눈에 보기·P0·P1(T04·T05·T09·T10·T12)·§10-1, docs/15 한눈에 보기·§5.1·§6.1\~§6.5·§6.8·§7.2\~§7.4·§8·§11, docs/18 §3.3·§6·§8.3·§8.4, docs/07 §5.
- 모델 카드·config: Hugging Face에서 config.json·README.md·모델 API 메타데이터(sha, 파라미터 수, license)만 받았다(2026-12-03). 가중치·tokenizer.json·tokenizer_config.json은 받지 않았다. 따라서 chat template 원문과 tokenizer의 세부는 이번에 읽지 못했다(미확인).
- 논문(alphaXiv 본문): Korthikanti 2022(§4.1·§5), Prabhu 2023(§2·§4·부록 C), Dodge 2020(§2\~§5), Biderman 2024(§3\~§4·부록 A), SmolLM2(§4·§5·부록 A·E·G), Titan-Llama(저장소 catalog A04; §3\~§4·부록 A).
- host 실측(읽기만): lscpu, /proc/meminfo, /proc/pressure, df, python import 시험. 노트북 정보는 저장소에 없는 것을 새로 확인하지 못했고 ARCHIVE(Melete 기록)를 읽었다.
- 아카이브 기록: Melete의 기록(ARCHIVE) 2026-10-09-notepc-cuda-verification.md, cuda-graph-probe의 README.md, 2026-10-11-learning-roadmap-feedback.md (읽기 전용).

## E1. 기반 후보의 모델 카드 확인 (확인일 2026-12-03, 수준: 공개 페이지)

### E1-1. 구조 (config.json)

| 모델 | HF 클래스 | 층 | hidden | FFN | Q/KV head | head_dim | rope θ | vocab | weight tying | 파라미터(safetensors 합계) | KV cache bytes/token (bf16, 어림) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| SmolLM2-135M(+Instruct) | LlamaForCausalLM | 30 | 576 | 1536 | 9/3 | 64 | 100,000 | 49,152 | 예 | 134,515,008 | 23,040 (=2×30×192×2) |
| SmolLM2-360M(+Instruct) | LlamaForCausalLM | 32 | 960 | 2560 | 15/5 | 64 | 100,000 | 49,152 | 예 | 361,821,120 | 40,960 (=2×32×320×2) |
| SmolLM2-1.7B(+Instruct) | LlamaForCausalLM | 24 | 2048 | 8192 | 32/32 (MHA) | 64 | 130,000 | 49,152 | 예 | 1,711,376,384 | 196,608 (=2×24×2048×2) |
| Qwen3-0.6B / -Base | Qwen3ForCausalLM | 28 | 1024 | 3072 | 16/8 | 128 | 1,000,000 | 151,936 | 예 | Base 596,049,920 / 파일 751,632,384 | 114,688 (=2×28×1024×2) |
| Qwen3-1.7B / -Base | Qwen3ForCausalLM | 28 | 2048 | 6144 | 16/8 | 128 | 1,000,000 | 151,936 | 예 | Base 1,720,574,976 / 파일 2,031,739,904 | 114,688 |

공통: 활성 함수 silu(SwiGLU), RMSNorm, attention bias 없음, dtype bfloat16. 위치 인코딩은 모두 RoPE이고 rope_scaling은 없다(config의 값이 null).

관찰 1: Qwen3 Instruct 저장소의 파일 파라미터 수가 Base보다 큰 것은 lm_head가 따로 저장돼 있기 때문이다(751,632,384 − 596,049,920 = 155,582,464 = 151,936 × 1,024; 2,031,739,904 − 1,720,574,976 = 311,164,928 = 151,936 × 2,048). config는 tie_word_embeddings=true다. 디스크·다운로드 크기 계산에 쓴다.

관찰 2: SmolLM2-1.7B는 KV head가 32개(MHA)라 token당 KV cache가 Qwen3-1.7B의 1.7배다. 8K context에서 약 1.6GB(어림: 196,608 × 8,192).

관찰 3: Qwen3-0.6B·1.7B는 head_dim 128에 QK-norm이 있다(docs/15 §6.2의 서술과 같다; QK-norm 필드는 config에 없고 모델 코드에 있다 → 코드 확인은 하지 않음, 미확인).

### E1-2. context 길이, 학습 data, 라이선스, 도구 호출

| 모델 | config 한도 | 카드·논문의 학습 때 길이 | 학습 token | 라이선스 | 도구 호출·구조화 출력 언급 |
|---|---|---|---|---|---|
| SmolLM2-135M | max_position 8,192 | 카드: base 평가 열 이름이 「SmolLM2-135M-8k」. 길이 확장 절차는 논문 §4.6이 1.7B에 대해 서술(2k→8k, 마지막 약 75B token 전 체크포인트에서 RoPE θ 130k로 이어 학습, long-context 문서 40%). 135M·360M에 대한 같은 서술은 명시 없음 | 2T (카드) | Apache-2.0 | Instruct 카드: 「function calling (for the 1.7B)」 → 135M·360M은 도구 호출을 지원한다고 말하지 않음 |
| SmolLM2-360M | 8,192 | 위와 같음(명시 없음) | 4T (카드) | Apache-2.0 | 위와 같음 |
| SmolLM2-1.7B | 8,192 | 논문 §4.1·§4.6·부록 A: 사전학습 2,048, 확장 후 8,192. NIAH(부록 G)와 HELMET(Table 11, 8k)이 있음 | 11T | Apache-2.0 | 카드: BFCL leaderboard 27%. 형식 안내문 instructions_function_calling.md 있음 |
| Qwen3-0.6B | 40,960 (Base는 32,768) | 카드 본문은 32,768. Base 카드: 3단계 사전학습, 3단계가 장문 이해(최대 32K까지 확장) | 36T, 119개 언어 (Base 카드) | Apache-2.0 | 카드 「Agentic Use」: 도구 호출 우수, Qwen-Agent 권장. thinking/non-thinking 전환(enable_thinking). non-thinking 권장 sampling이 있고 thinking에서는 greedy 사용 금지(카드 권고) |
| Qwen3-1.7B | 40,960 (Base 32,768) | 같음 | 같음 | Apache-2.0 | 같음 |

- 주의: Qwen3 카드는 thinking 모드에서 greedy decoding 금지를 권고한다. 우리 harness는 greedy를 고정하므로 반드시 enable_thinking=False로 둬야 한다(제안).
- 주의: SmolLM2의 한도 8,192에서 분량 단계 「over」(docs/15: 2W/4W/8W = 16K/32K/64K)는 모두 한도 밖이다. ctx-full은 「불가」로 기록하는 것이 맞고, 외삽은 약속하지 않는다.
- 카드가 보고한 평가 수치(저자 보고, 카드 그대로; 척도가 다른 표기는 그대로 둠)

| 모델 | 카드 수치 |
|---|---|
| SmolLM2-135M base | HellaSwag 42.1, ARC(평균) 43.9, PIQA 68.4, MMLU(cloze) 31.5, CommonsenseQA 33.9, TriviaQA 4.1, Winogrande 51.3, OpenBookQA 34.6, GSM8K(5-shot) 1.4 |
| SmolLM2-135M-Instruct | IFEval(평균) 29.9, MT-Bench 19.8(척도 명시 없음), HellaSwag 40.9, ARC 37.3, PIQA 66.3, MMLU(cloze) 29.3, BBH(3-shot) 28.2, GSM8K 1.4 |
| SmolLM2-360M base | HellaSwag 54.5, ARC 53.0, PIQA 71.7, MMLU(cloze) 35.8, CommonsenseQA 38.0, TriviaQA 16.9, Winogrande 52.5, OpenBookQA 37.4, GSM8K 3.2 |
| SmolLM2-360M-Instruct | IFEval 41.0, MT-Bench 3.66, HellaSwag 52.1, ARC 43.7, PIQA 70.8, MMLU(cloze) 32.8, BBH 27.3, GSM8K 7.43 |
| SmolLM2-1.7B base | HellaSwag 68.7, ARC 60.5, PIQA 77.6, MMLU-Pro 19.4, CommonsenseQA 43.6, TriviaQA 36.7, Winogrande 59.4, OpenBookQA 42.2, GSM8K 31.0 |
| SmolLM2-1.7B-Instruct | IFEval 56.7, MT-Bench 6.13, HellaSwag 66.1, ARC 51.7, PIQA 74.4, MMLU-Pro 19.3, BBH 32.2, GSM8K 48.2 |
| Qwen3-0.6B·1.7B (Instruct·Base 카드) | 카드에 평가 수치 표가 없음(기술 보고서에 있다고만 안내; 보고서 미열람) |
| SmolLM2-1.7B 장문(논문 부록 G, Table 11, 8k) | HELMET Recall 36.38 (Llama3.2-1B 55.81, Qwen2.5-1.5B 66.94) — 1.7B의 장문 회수는 비교 모델보다 약하다 |

→ 계획에 주는 뜻: 135M의 MMLU(cloze) 31.5는 4지선다 무작위 25%에 가깝다. 지식이 아니라 「주어진 context에서 읽기」 능력을 시험대의 기준으로 삼아야 하고, 135M이 context 안의 근거를 쓸 수 있는지는 카드가 말해 주지 않는다. §E2의 천장 시험이 이것을 잰다.

### E1-3. 신규·보조 후보 (1B 미만 우선, 2026년 기준)

| 모델 | 구조(config) | 파라미터 | context | 라이선스 | 학습 | 도구 호출 | retrofit 적합 | 수준 |
|---|---|---|---|---|---|---|---|---|
| Granite-4.0-350M (+Base) (IBM, 카드 2025-10-28) | GraniteMoeHybridForCausalLM이지만 layer_types 28개 전부 attention, hidden 1024, FFN 2048(SwiGLU), 16/4 head, head_dim 64, RoPE θ 1e7, vocab 100,352, tie. μP 계수(embedding_multiplier 12, residual 0.263, logits_scaling 4, attention_multiplier 0.015625)가 있다. mamba_\* 필드는 있으나 이 변종은 쓰지 않음 | 352,379,904 | 32,768 (config·카드) | Apache-2.0 | 약 15T token, 4단계(10T+2T+2T+0.5T); 언어 12개(한국어 포함) | 카드에 도구 호출 예시 있음. 카드 BFCL v3 = 39.32 (350M dense) | 중간: Llama 클래스가 아니고 μP 계수 때문에 어댑터 비용이 든다. 대신 32K context | 공개 페이지 |
| Qwen3.5-0.8B (+Base) (Qwen, 2026-03-02) | Qwen3_5ForConditionalGeneration(비전 인코더 포함). text: 24층 = 6×(3×Gated DeltaNet→FFN + 1×Gated Attention→FFN), hidden 1024, FFN 3584, attention 8Q/2KV head_dim 256, vocab 248,320 | 873,438,784(비전 포함) | 262,144 | Apache-2.0 | 카드: 비전·언어 통합, non-thinking 기본 | 카드: BFCL-V4 보고, tool-call parser 지원 | 부적합: 이미 재귀(delta-rule) 상태를 가진 구조라 「Transformer 기반 위에 얹는다」는 가설과 다르다. 비교 대상으로만 의미(docs/15의 판단과 같음) | 공개 페이지 |
| LFM2-350M (Liquid, HF 최종 수정 2026-08-05) | Lfm2ForCausalLM, 16층(attention 6층 + 짧은 conv 10층), hidden 1024, ff 6656, 16/8 head, vocab 65,536 | 354,483,968 | 카드 32,768 / config 128,000 (불일치) | LFM Open License v1.0 (조건부; 전문 미열람) | 10T token, 영어 75%, 8개 언어(한국어 포함) | 카드: pythonic 호출 + 전용 특수 token | 부적합(하이브리드). 라이선스 확인 필요 | 공개 페이지 |
| OLMo-2-0425-1B (AI2) | Olmo2ForCausalLM, 16층, hidden 2048, FFN 8192, 16/16 head, vocab 100,352, tie 아님 | 1.48B (1B 미만 아님) | 4,096 | Apache-2.0 | 데이터·중간 체크포인트 공개(stage1 4T, stage2 50B) | 명시 없음 | 참고용(오염 점검에 유리하나 context 4K) | 공개 페이지 |
| Gemma-3-270m (Google) | HF API: 268,098,176 파라미터, license 「gemma」, gated(수동 승인) | 268M | config 읽기 401 | Gemma 약관 | — | — | 미확인(config·카드 읽기 불가) | 미확인 |
| MobileLLM-R1-360M/950M (Meta) | HF API: gated, license 「other」, config·카드 읽기 401 | 359M / 950M | — | — | — | — | 미확인 | 미확인 |

- 판단(제안): 1B 미만에서 SmolLM2-135M·360M을 대체할 「확실히 더 나은 Llama 계열」은 찾지 못했다. Granite-4.0-350M은 지시 따르기(IFEval 평균 55.4)와 장문(32K)이 360M급 중 가장 낫다(카드 수치; 동일 조건의 비교는 아님). 대신 어댑터 비용이 든다.

### E1-4. revision hash (HF API, 2026-12-03 조회, 저장소 브랜치 main 기준; 최종 수정일)

| 저장소 | sha | 최종 수정 |
|---|---|---|
| HuggingFaceTB/SmolLM2-135M | 93efa2f097d58c2a74874c7e644dbc9b0cee75a2 | 2025-02-06 |
| HuggingFaceTB/SmolLM2-135M-Instruct | 12fd25f77366fa6b3b4b768ec3050bf629380bac | 2025-09-22 |
| HuggingFaceTB/SmolLM2-360M | f8027fd0eaeea54caa13c31d31b9fdc459c38b49 | 2025-02-06 |
| HuggingFaceTB/SmolLM2-360M-Instruct | a10cc1512eabd3dde888204e902eca88bddb4951 | 2025-09-22 |
| HuggingFaceTB/SmolLM2-1.7B | effd688a12921b4cc83e3312b6feb579f70f9c71 | 2025-02-06 |
| HuggingFaceTB/SmolLM2-1.7B-Instruct | 31b70e2e869a7173562077fd711b654946d38674 | 2025-04-21 |
| Qwen/Qwen3-0.6B | c1899de289a04d12100db370d81485cdf75e47ca | 2025-07-26 |
| Qwen/Qwen3-0.6B-Base | da87bfb608c14b7cf20ba1ce41287e8de496c0cd | 2025-07-26 |
| Qwen/Qwen3-1.7B | 70d244cc86ccca08cf5af4e1e306ecf908b1ad5e | 2025-07-26 |
| Qwen/Qwen3-1.7B-Base | ea980cb0a6c2ae4b936e82123acc929f1cec04c1 | 2025-07-26 |
| ibm-granite/granite-4.0-350m | bd8a1497065c0d6ba1ef19af6b0d2b14bacf71c2 | 2025-10-23 |
| ibm-granite/granite-4.0-350m-base | a50b46cef21c8a86b15f0496cb794487a78a910b | 2025-10-23 |
| Qwen/Qwen3.5-0.8B | 2fc06364715b967f1860aea9cf38778875588b17 | 2026-03-02 |
| Qwen/Qwen3.5-0.8B-Base | dc7cdfe2ee4154fa7e30f5b51ca41bfa40174e68 | 2026-04-23 |
| LiquidAI/LFM2-350M | f37d3f5c8c5484bc01dad379a595cf4c68c4e70e | 2026-08-05 |
| allenai/OLMo-2-0425-1B | a1847dff35000b4271fa70afc5db10fd29fedbdf | 2025-05-28 |

URL 형식: https://huggingface.co/<저장소>. SmolLM2-135M-Instruct·360M-Instruct는 docs/15 확인(2026-11-17) 뒤인 2025-09-22에 마지막 수정이 있다(날짜가 확인 시점보다 앞이므로 docs/15 확인 당시에도 이 revision이었을 가능성이 높으나, docs/15는 revision hash를 적지 않았다). 계획 문서는 위 hash를 manifest에 고정해야 한다(§E5).

docs/15 §6.2와의 대조: 구조 값(층, hidden, FFN, head, vocab, tie), 파라미터 수(135M 134.5M, 360M 361.8M)는 일치한다. 차이: (a) docs/15는 Qwen3-1.7B의 라이선스를 0.6B 카드 기준으로 적었는데 이번에 1.7B·1.7B-Base 카드와 API에서 Apache-2.0을 직접 확인했다. (b) docs/15는 Qwen3-0.6B context를 적지 않았다: Instruct config 40,960, Base 32,768, 카드 본문 32,768.

## E2. 기반 선택 기준과 선택 spike (P1-T04)의 설계 (제안)

원칙: 임계값 θ는 자리표시자다(dev 세계의 첫 pilot에서 정하고 봉인 전에 고정). 모든 시험은 greedy, 같은 세계 생성기 seed 묶음, 같은 prompt 템플릿으로 모델만 바꾼다. 모든 모델에 대해 같은 코드로 한다.

세계 생성기는 다른 조사(data-spec.md)의 산출물이다. 이 spike는 dev 세계 10개 × 질문 20개(과제 4종 × 5문항) = 200문항을 쓴다(제안; 숫자는 자리표시).

| # | 기준 | 절차 | 판정 형식 | 어디서 |
|---|---|---|---|---|
| C1 | 천장: 근거 조각을 주면 푸는가 | 질문마다 gold 근거 조각(1~k개)만 context에 넣고 묻는다(D 전체가 아님). 답은 (a) 자유 생성 (b) 후보 log-prob 선택, 둘 다 채점한다. 과제 종류별 정확도를 따로 낸다 | ceil_free ≥ θ_c1 이고 (과제 4종 모두 ≥ θ_c1' ) → PASS. ceil_free < θ_c1 이고 ceil_scored ≥ θ_c1 → 「형식 병목」 | host(CPU)·노트북 |
| C2 | 바닥: 정보 없이 못 푸는가 | (i) 근거 없음(base arm) (ii) 무관한 조각만(오염 대조) (iii) 정답 prior만 쓰는 대조(가장 흔한 답, 복사 baseline) | acc(none) ≤ 무작위 + δ 이고 gap = ceil_free − acc(none) ≥ θ_g → PASS. gap < θ_g → 세계 난이도 조정(dev에서만) | host |
| C3 | 12GB에서 학습이 되는가 | 같은 모델에서 (a) LoRA r=16(7행렬 전부) (b) 모듈 stub(T05, 4층) 두 경우의 forward+backward를 s=1K·2K·4K·8K에서 1 step씩 돌려 torch.cuda.max_memory_allocated와 step 시간을 기록 | peak ≤ 0.9 × 사용 가능 VRAM (@s=4K, 마이크로 배치 1) → PASS. 사용 가능 VRAM은 spike의 첫 측정(nvidia-smi와 torch.cuda.mem_get_info) | 노트북 |
| C4 | host CPU에서 gate가 감당할 시간인가 | 같은 evidence 조건에서 호출 1회의 prefill·decode 시간을 2K·8K에서 5회 측정하고, §E4의 식으로 gate 벽시계를 계산 | 층 (ii) 행렬 1회 ≤ T_gate (자리표시: 하룻밤 24시간 이하) → PASS | host |
| C5 | 지시를 따르는가(형식 준수) | 정해진 형식 4가지: JSON 답, 「모른다」 표시 문구, 요약 상한 token 준수, 정해진 token으로 끝내기. 각 N=50 | 준수율 ≥ θ_f(자리표시 0.9). 못 하면 형식 병목 → constrained decoding을 모든 arm에 동일하게 허용할지 기록(허용 여부는 계획 작성자 결정) | host·노트북 |
| C6 | agent loop가 되는가 | 도구 호출 형식(읽기·쓰기·검색 3개)으로 단순 과제(파일에서 한 줄 읽기)부터 6 step 이내 완주를 N=50 | 완주율 ≥ θ_a(자리표시 0.8) → agent arm을 연다. 아니면 「해당 없음」과 실패 유형을 기록 | host·노트북 |

추가 시험(제안) C7 context 건전성: pass-key 합성 시험을 1K·2K·4K·8K에서(위치 5곳 × 10 사례). 목적은 분량 단계 near(0.85W)에서 모델 자체가 읽기 한계에 닿았는지, 아니면 arm 방식의 문제인지 가르는 것이다. SmolLM2-1.7B는 8K NIAH를 논문(부록 G)이 보고하지만 135M·360M은 보고 없음(명시 없음).

결과 기록: 모델 × 기준의 표 하나, 칸마다 값·표본 수·신뢰구간(질문 단위 bootstrap)·판정. 판정이 PASS/형식 병목/FAIL 셋 중 하나가 되도록 칸의 문구를 고정한다.

표본 크기 감각(어림): 200문항에서 비율 0.5의 표준오차 = sqrt(0.5×0.5/200) = 3.5%p, 95% 구간 ±6.9%p. 과제 4종으로 나누면 종별 50문항이라 ±14%p이다. 따라서 θ 근처의 모델은 문항을 늘려 다시 잰다.

135M이 너무 약할 때의 대안 순서(제안; 앞 단계가 안 되고 그 이유가 확인됐을 때만 다음으로)

1. 평가 방식을 바꾼다(모델은 그대로): 자유 생성 대신 후보 log-prob 선택 또는 constrained decoding. 형식 병목일 때.
2. SmolLM2-135M-Instruct ↔ base를 바꿔 본다(템플릿 차이가 병목일 때).
3. SmolLM2-360M(Instruct). 같은 Llama 구조라 retrofit 어댑터·harness 코드가 그대로고 12GB 학습이 된다(§E3). 호출 시간 약 2.7배(§E4).
4. 병행 spike: Qwen3-0.6B(QK-norm; 한국어 포함 119개 언어; vocab이 커서 logits 메모리 주의)와 Granite-4.0-350M(32K context; 어댑터 비용). 둘 다 12GB 학습이 된다.
5. SmolLM2-1.7B-Instruct(또는 Qwen3-1.7B). 도구 호출을 카드가 지원한다. 노트북에서 retrofit 학습은 어렵다(모듈 학습 2K에서 12GB 근처, §E3). 같은 기반 비교는 추론(P0 층 (ii))에만 쓰고 학습이 필요한 phase는 클라우드(E9).

선택 규칙(제안): C1·C2·C3·C4가 모두 PASS인 가장 작은 모델을 P1 기반으로 한다. C5·C6가 FAIL이면 해당 arm(ctx-compact·agent)을 「해당 없음」으로 하고 P1 보고서에 이유를 적는다(docs/18 §6.3과 같은 취급).

세계 규모와 분량: W가 모델마다 다르다(SmolLM2 8,192, Granite 32,768, Qwen3 32,768). 같은 비율(0.25W/0.85W/2W~8W)을 쓰면 Granite·Qwen3의 절대 token 수가 4배다. host gate의 벽시계가 4배로 늘 수 있으므로 served W를 모델 카드 한도가 아니라 실험이 정한 값(예: 8,192)으로 고정하는 방안을 같이 본다(docs/18 §6.4의 「served W」 기록 규칙과 같은 방향).

## E3. 노트북 12GB에서의 학습 메모리와 속도 어림

### E3-1. 전제와 식 (제안·어림)

기호: N = 전체 파라미터, N_body = 비임베딩, N_emb = vocab × hidden, L = 층 수, d = hidden, d_kv = KV head × head_dim, f = FFN 폭, V = vocab, tok = 마이크로 배치의 token 수(= b×s), s = 한 시퀀스 길이.

(1) 가중치: bf16이면 2N byte, fp32이면 4N byte.

(2) 최적화 상태: 전체 미세조정 = fp32 master 4N + grad 4N + Adam m·v 8N = 16N + bf16 사본 2N. LoRA·모듈 학습 = 16 × N_trainable.

(3) activation(역전파용 저장): token당 층당 a_layer = 2 × (7d + 3·d_kv + 4f) byte (bf16, SDPA/flash attention 가정, SwiGLU Llama 계열). 근거: Korthikanti 2022 Eq.(1)이 같은 방식으로 센 값은 층당 sbh(34 + 5as/h) byte이다(본문 일부 §4.1: attention 블록 11sbh + 5as²b, MLP 19sbh, layer norm 4sbh). 34는 17개 원소 × 2B이다. 내 식은 같은 방법을 Llama(SwiGLU, GQA)에 옮겼고 dropout mask와 s² 항은 뺐다. 오차 ±30%(근거 없는 어림에 가깝다).

a_layer: 135M = 21.5KB, 360M = 35.8KB, 1.7B = 106.5KB. token당 전층 합: 135M 645KB, 360M 1.15MB, 1.7B 2.56MB.

(4) attention의 s² 항: eager attention이면 층당 5·a·s²·b byte(Korthikanti Eq.(1)의 5as/h 항)가 더 든다. 135M(a=9)에서 s=2K는 층당 189MB → 30층 5.7GB, s=4K는 22.6GB, s=8K는 90GB. 따라서 s ≥ 2K는 SDPA(flash 또는 memory-efficient)가 필수다. torch 2.9.1+cu128이 sm_120에서 flash backend를 제공하는지는 확인하지 못했다(미확인; T04 첫 측정 항목). 없으면 memory-efficient backend(O(s))를 쓴다.

(5) logits: token당 V × 10 byte(bf16 2 + fp32 상향 4 + grad 4)를 loss 계산 위치 수만큼. f_logit = 전체 token 중 loss를 계산하는 비율. V=49,152에서 s=8K 전부 계산하면 4.0GB, Qwen3(V=151,936)는 12.4GB다. 해법: 답 token 위치만 lm_head를 통과시키거나(f_logit ≈ 0.1) chunked cross-entropy를 쓴다.

(6) 고정 부담: CUDA context·cuBLAS workspace 등 약 1.2GB(근거 없는 어림).

(7) gradient checkpointing(층 경계만 저장): activation = 2·d·L·tok + a_layer·tok (한 층 재계산). Korthikanti 부록의 full recomputation은 층당 2sbh이다(Table 2, 본문 일부 §5). 시간은 전방 1회가 늘어난다: 전체 미세조정 6N→8N(+33%), 기반 고정(입력 기울기만) 4N→6N(+50%). Korthikanti는 full recomputation의 시간 overhead를 30~40%로 보고한다(본문 일부 §1, §5).

(8) 누적 gradient: activation은 마이크로 배치 크기에만 비례한다. 유효 배치를 키워도 메모리는 늘지 않는다. 속도는 거의 같고, 마이크로 배치가 너무 작으면(수백 token) 소형 모델은 GPU를 못 채워 느려진다(docs/15 §6.7의 지적과 같은 방향).

(9) mixed precision: bf16 autocast + fp32 master. fp32로 전부 하면 activation·가중치가 2배다. 이 표는 bf16 기준이다. 노트북 GPU(sm_120)의 bf16 지원은 Melete 기록의 CUDA matmul 확인(2026-10-09)은 있으나 bf16 학습 시험은 기록에 없다(미확인).

(10) 기억 모듈 학습(다): 기반 고정, 모듈 N_new = n_retro × c × d² (docs/15 §6.1과 같은 식, c=8, n_retro=4). 안쪽 갱신이 chunk c_tok = 256 token마다, 한 chunk에서 k_inner step이면 바깥 gradient가 지나가는 상태 snapshot 수는 (s/c_tok) × k_inner이다. snapshot 메모리 = (s/c_tok) × k_inner × p_mem × 4B × n_mem_layers (p_mem ≈ 2d²: 2층 MLP 기억 가정). 모듈 구간의 activation은 1차 근사에서 약 1.3배, 2차 미분(안쪽 gradient를 통과하는 이중 역전파)에서 약 3배로 어림한다(근거 없는 어림; Titan-Llama 본문은 기억 모듈이 4개 층에 있고 17.23M trainable임을 보고하나(부록 A.2) 안쪽 갱신을 2차로 미분하는지는 읽은 범위에서 명시 없음).

- 주의(제안): 안쪽 gradient를 detach하는 1차 근사는 메모리·시간이 싸지만, 쓰기 경로의 key·value 사영은 바깥 손실로부터 gradient를 못 받는다(안쪽 gradient가 상수가 되므로). 즉 「무엇을 쓸지」를 바깥 loop로 배우려면 2차(또는 쓰기 경로에 별도 신호)가 필요하다. 1차 근사가 쓰기 경로를 학습시키는지는 T05 spike에서 확인해야 한다(미확인).
- 하위 층 절약(제안): 모듈이 가장 낮은 층 j0보다 아래의 층들은 gradient가 필요 없어 activation을 저장하지 않는다. activation이 (L − j0)에 비례해 줄어든다. 모듈을 위쪽 층에 두면 메모리가 줄지만 읽기 경로가 아래층에 있을 때는 소용이 없다.

(11) 사용 가능 VRAM: 12,227MiB = 12.8GB(1e9 기준). Windows가 화면을 같은 GPU로 그리면 0.5~1GB를 쓴다. 아래 표에서는 11GB를 안전 한계로 본다(근거 없는 어림; T04의 첫 측정이 교체).

### E3-2. 최대 메모리 어림 (GB = 1e9 byte, 마이크로 배치 b=1, bf16, SDPA, f_logit=0.1, 안쪽 snapshot은 별도 열; 계산 스크립트)

| 모델 | s | (가) 전체 FT | (가) 전체 FT + ckpt | (나) LoRA r=16(7행렬) | (나) LoRA + ckpt | (다) 모듈 1차 근사 | (다) 모듈 2차 (snapshot k=1 포함) | (다) 모듈 2차 (k=4 포함) |
|---|---|---|---|---|---|---|---|---|
| 135M | 1K | 4.3 | 3.7 | 2.3 | 1.7 | 2.4 | 2.5 | 2.7 |
| 135M | 2K | 5.0 | 3.8 | 3.0 | 1.8 | 3.1 | 3.5 | 3.7 |
| 135M | 4K | 6.5 | 4.1 | 4.4 | 2.0 | 4.6 | 5.4 | 5.9 |
| 135M | 8K | 9.3 | 4.5 | 7.2 | 2.4 | 7.5 | 9.0 | 10.1 |
| 360M | 1K | 8.9 | 7.9 | 3.3 | 2.2 | 3.7 | 4.0 | 4.4 |
| 360M | 2K | 10.2 | 8.0 | 4.5 | 2.4 | 4.9 | 5.6 | 6.3 |
| 360M | 4K | 12.6 | 8.3 | 7.0 | 2.7 | 7.5 | 9.0 | 10.4 |
| 360M | 8K | 17.5 | 8.9 | 11.9 | 3.3 | 12.5 | 15.4 | 18.3 |
| 1.7B | 1K | 34.7 | 32.3 | 7.6 | 5.2 | 9.6 | 10.8 | 12.5 |
| 1.7B | 2K | 37.3 | 32.5 | 10.2 | 5.4 | 12.4 | 15.0 | 18.2 |
| 1.7B | 4K | 42.7 | 33.0 | 15.6 | 6.0 | 18.0 | 23.1 | 29.5 |
| 1.7B | 8K | 53.3 | 34.1 | 26.3 | 7.0 | 29.2 | 39.4 | 52.3 |

- LoRA는 rank 16이 7개 행렬 전부: 학습 파라미터 135M 4.88M, 360M 8.68M, 1.7B 18.09M(식: 층 × Σ(in+out) × r). 최적화 상태는 16B × 4.88M = 78MB로 작다. 메모리는 activation과 logits이 지배한다.
- 모듈: n_retro=4, c=8 → N_new 135M 10.6M, 360M 29.5M, 1.7B 134.2M. (다)의 ckpt 열은 계산하지 않았다(LoRA + ckpt 열 + 16·N_new 정도로 보고 모듈 구간 activation을 더한다: 2차에서 약 2 × a_layer × 4층 × tok, 135M@8K = 1.4GB).
- 판정(11GB 한계, 어림):
  - 135M: 모든 경우가 s=8K까지 들어간다. 단 (다) 2차 + k=4 + 8K는 10.1GB로 한계에 가깝다 → checkpointing 또는 s=4K로 줄인다.
  - 360M: (가) 전체 FT는 ckpt가 필요(8K에서 8.9GB). (나) LoRA는 4K까지 ckpt 없이, 8K는 ckpt 필요. (다) 2차는 4K까지 OK, 8K는 ckpt 없이는 불가(15.4GB).
  - 1.7B: (가) 전체 FT는 불가(최소 32GB). (나) LoRA는 ckpt를 쓰면 8K까지 7.0GB로 가능하다. (다) 1차는 2K까지(12.4GB는 초과에 가까워 ckpt 필요), 2차는 불가에 가깝다. 즉 1.7B에서 모듈 학습은 노트북에서 ckpt와 s ≤ 2K일 때만 시도할 수 있고 기본 계획으로 삼으면 안 된다.
- 위 표는 f_logit=0.1 가정이다. f_logit=1(전 위치 loss)이면 135M 전체 FT 8K는 12.9GB로 한계를 넘는다(logits만 3.6GB 증가). Qwen3·Granite(V ≥ 100K)는 같은 조건에서 logits가 2~3배라 chunked CE가 필수다.

### E3-3. token/초 어림 (유효 TFLOPS 가정 → 식)

식: token/s = 유효 FLOPS / (token당 FLOPs). token당 FLOPs: 전체 FT = 6·N_eff, 기반 고정 + 입력 gradient 통과(LoRA·모듈) = (2 + 2·bwd)·N_eff (bwd=1.0), N_eff = N_body + f_logit·N_emb (f_logit=0.2; docs/15 §6.1과 같은 형태). checkpointing은 +2·N_eff.

유효 TFLOPS(낮게 / 기준 / 높게, 근거 없는 어림): 135M = 8 / 15 / 25, 360M = 12 / 22 / 35, 1.7B = 20 / 35 / 50. 근거: 노트북 GPU는 NVIDIA 50 시리즈 노트북 사양에서 5888 CUDA core, 메모리 대역폭 672GB/s, AI TOPS 992(2차 출처: 검색 결과 요약)다. AI TOPS가 FP4 희소 기준이라면 BF16 dense는 약 992/8 = 124 TFLOPS로 환산되지만 이 환산은 확인하지 못했다(미확인). docs/15 §6.7의 MFU 0.15\~0.28(소형)을 124 TFLOPS에 곱하면 19\~35이고, 노트북 전력 제한을 고려해 낮췄다.

| 모델 | 경우 | GFLOP/token | token/s (낮게 / 기준 / 높게) |
|---|---|---|---|
| 135M | (가) 전체 FT | 0.67 | 11.9K / 22.3K / 37.2K |
| 135M | (가) 전체 FT + ckpt | 0.89 | 8.9K / 16.8K / 27.9K |
| 135M | (나) LoRA | 0.47 | 17.0K / 31.9K / 53.2K |
| 135M | (다) 모듈(순차 경로 overhead 전) | 0.45 | 17.9K / 33.5K / 55.9K |
| 360M | (가) 전체 FT | 1.94 | 6.2K / 11.3K / 18.0K |
| 360M | (가) 전체 FT + ckpt | 2.59 | 4.6K / 8.5K / 13.5K |
| 360M | (나) LoRA | 1.36 | 8.8K / 16.2K / 25.7K |
| 360M | (다) 모듈(overhead 전) | 1.30 | 9.3K / 17.0K / 27.0K |
| 1.7B | (가) 전체 FT | 9.79 | 2.0K / 3.6K / 5.1K (메모리가 안 맞아 노트북 불가) |
| 1.7B | (나) LoRA | 6.85 | 2.9K / 5.1K / 7.3K |
| 1.7B | (다) 모듈(overhead 전) | 6.52 | 3.1K / 5.4K / 7.7K |

(다)의 순차 쓰기 경로 overhead: chunk를 순차로 갱신하므로 위 값에 나눗셈 계수를 더한다. 1차 근사 1.3 / 2.0 / 4.0, 2차 미분 1.6 / 3.0 / 6.0(낮게 / 기준 / 높게, 근거 없는 어림; docs/15는 retrofit 층 1개의 시간을 일반 층의 kappa=1.5/3/6배로 가정하고 층 비율에 반영한다. 내 계수는 전체 시간에 걸린 값이라 같은 형태가 아니다). 그 결과 (다)의 실효 token/s: 135M 1차 43.0K / 16.8K / 4.5K(빠름 / 기준 / 느림), 2차 34.9K / 11.2K / 3.0K; 360M 1차 20.8K / 8.5K / 2.3K, 2차 16.9K / 5.7K / 1.5K.

### E3-4. docs/15 §6.8과의 대조

| 항목 | docs/15 §6.8 | 이 조사 | 같은가 |
|---|---|---|---|
| 학습 메모리 식 | 2N_total + 16N_new + activation(층 × token × (30d + 6·FFN) × 0.5) + logits(f_logit × token × V × 4 × 2) + 1.5GB | 2N + 16N_new + activation(token × L × 2·(7d + 3d_kv + 4f)) + logits(token × V × 10 × f_logit) + 1.2GB | 형태는 같다. activation 계수 135M: docs 13.2KB/token/층(0.5 포함) 대 내 21.5KB(0.5 없음). 0.5를 곱하면 10.8KB로 ±20% |
| 135M 모듈 학습 16K token/step | 8.66 GB (P50) | b=8×2K 단일 배치 가정 시 약 13~14GB(내 식, 0.5 미적용). 2K씩 누적하면 3.1GB(표) | 단일 배치로 16K를 올리면 같은 크기. 마이크로 배치로 쪼개면 훨씬 작다 |
| 전체 미세조정 135M | 13.3 GB (16K token/step, activation 34d·L·token) | 마이크로 배치 2K: 5.0GB, 마이크로 배치 16K: 약 14GB | 같은 식. 차이는 「한 번에 올리는 token 수」다 |
| 1.7B 모듈 학습 | 29.9 GB (P50) | 16K token을 한 번에: 약 45GB(0.5 미적용) → 0.5 적용 시 약 25~30GB | 일치 |
| 노트북 판정 | 135M은 거의 맞고 TR-1A 전체 FT 13GB는 batch 축소 필요, 1.7B 불가 | 135M·360M은 마이크로 배치 1 + ckpt로 전부 가능. 1.7B 불가(전체 FT), 모듈은 ckpt·2K 한정 | 결론은 같고, 「batch 축소」가 마이크로 배치와 누적으로 해결된다는 점을 계획에 명시할 것 |

차이의 이유 세 가지: (1) docs/15는 step당 token 수를 마이크로 배치로 읽는다. 누적을 쓰면 activation이 줄어든다. (2) 기반이 얼어 있을 때 선형층의 입력 저장을 생략하는 0.5 계수는 모듈 외 층에 LoRA가 없을 때만 맞다. LoRA를 모든 선형에 붙이면 입력이 필요해 0.5가 틀린다. (3) 내 식은 s² 항을 SDPA 가정으로 뺐다. eager attention이면 §E3-1(4)의 값을 더해야 한다.

- 시간 단위 대조: docs/15 §6.5의 노트북 대안 「학습 55.0시간」은 checkpoint 6 × seed 5 × 1.5억 token = 4.5e9 token이므로 약 22.7K token/s다. 내 기준(135M, 2차 아님, 1차 근사 overhead 2.0)은 16.8K token/s로 약 25% 낮다. 같은 크기의 어림이다.

## E4. host CPU 추론 속도 어림

### E4-1. host 사실(실측, 2026-12-03)

- CPU: AMD Ryzen 7 255 (lscpu). 8코어 × 2스레드 = 16 논리 CPU. L2 8MiB(코어당 1MiB), L3 16MiB. 최대 4.97GHz. AVX-512(F, BW, VL, VNNI, BF16 포함) 지원. 코어 8개이므로 docs/09·docs/15의 「16코어」는 「16스레드」로 고쳐야 한다. SMT 짝은 CPU i와 i+8이다(lscpu -e).
- 장비: DMI 제품명 「SER」(Beelink SER 계열 미니 PC로 보인다; 2차 판단). 메모리 종류·속도는 root 권한 없이 못 읽었다(미확인). 이 계열이 DDR5-5600 듀얼 채널(이론 89.6GB/s)이라고 가정한다(근거 없는 어림).
- RAM 총량 27GB(MemTotal 28,474,504 kB), 가용 약 20GB, swap 25GB 중 약 11GB 사용 중(측정 시점). CPU PSI some avg300 0.40, memory PSI some total 누적 8.7e9us. 다른 작업과 같이 쓰는 환경임을 확인.
- 루트 디스크 여유 70GB(93% 사용). 보조 HDD(4TB) 여유 3.3TB.
- 소프트웨어: 시스템 Python 3.14.3. torch·transformers import 실패. llama-cli·llama-server·llama-bench가 PATH에 없다(다른 위치에 있을 수 있으나 찾지 않았다; docs/09 §10-1이 말한 로컬 llama.cpp Qwen3-8B GGUF의 위치는 미확인). uv는 있다.

### E4-2. 공개 측정치와 환산

| 출처 | 장비 | 모델·양자화 | 측정 | 값 |
|---|---|---|---|---|
| mgroeber.de, 「Benchmarking llama.cpp on legacy hardware」 (2차 출처; 공개 페이지) | Lenovo Yoga 7 2-in-1 Gen 10 (2025), Ryzen AI 7 350 (Zen 5, AVX-512), 32GB, CPU만 | llama 7B (6.74B) Q4_0 (3.56GiB), llama-bench | pp512 / tg128, 4·8·16 스레드 | pp 31.37 / 35.84 / 36.16 t/s, tg 10.49 / 10.27 / 10.06 t/s |
| geerlingguy/ai-benchmarks (2차) | Framework 13 (Ryzen AI 5 340), CPU | llama3.2:3b (Ollama 기본 양자화, 명시 없음) | 생성 속도 | 23.81 token/s |
| 같은 출처 | 여러 장비 | 같음 | 같음 | 위 외 CPU 행: MetaComputing 13.10, MS-R1 12.12, Intel N150 9.06 token/s (prefill 없음) |

- 환산 1(decode): Q4_0 7B의 tg 약 10 t/s는 가중치 3.82GB를 읽는 속도로 약 39GB/s(= 3.82 × 10.3)다. 이 장비는 8스레드 이상에서 tg가 늘지 않는다(10.49→10.27→10.06): decode는 메모리 대역폭에 묶인다. 우리 host(8코어, DDR5 가정)의 유효 대역폭을 같은 39GB/s로 두면 decode 상한 = 39GB/s ÷ (가중치 byte). 이것은 측정이 아니라 환산이다(근거 없는 어림: 두 장비의 대역폭이 같다고 둠).
- 환산 2(prefill): pp512 약 36 t/s × 2 × 6.74e9 FLOP = 약 0.48 TFLOPS 유효(양자화 정수 경로). 우리 host의 prefill 유효 처리량을 0.3~0.5 TFLOPS로 본다(Zen 4가 Zen 5보다 AVX-512 처리량이 낮을 수 있어 0.7배로 보수적으로; 근거 없는 어림).
- 환산 3(스레드): 두 번째 장비에서 4→8→16 스레드가 prefill +14%·+1% , decode −2%·−2%이다. 물리 코어 수(8)만 쓰는 것이 낫다는 뜻(제안: llama.cpp -t 8, torch.set_num_threads(8), CPU 0~7에 고정).
- 135M·360M 같은 소형 모델에 대한 llama.cpp CPU 공개 측정은 이번 검색에서 찾지 못했다(「없다」가 아니라 「찾지 못했다」). dispatchAI/speed-benchmark 데이터셋에 SmolLM2-135M-Instruct CPU 값 59.7이 있으나 prefill/decode 구분과 장비·단위가 불명확해 쓰지 않았다.

### E4-3. 이 host의 token/초 어림 (근거 없는 어림; 식은 위 환산)

기본 식: prefill token/s ≈ 0.4 TFLOPS ÷ (2 × N_body × attention 보정); decode token/s ≈ min(39GB/s ÷ 가중치 byte, 소프트웨어 상한).

attention 보정 = 1 + 4·L·d·(n/2) / (2·N_body) (n = 입력 길이; docs/15 §6.1의 형태와 같음). 135M에서 n=2K는 1.33배, 8K는 2.3배.

| 모델 | backend | prefill token/s (짧은 context) | decode token/s | 근거 |
|---|---|---|---|---|
| 135M | llama.cpp Q8_0 | 2,300 | 180 | pp: 7B pp 36 t/s × (6.74B / 0.106B) = 2,290. tg: 39GB/s ÷ 0.14GB(가중치) = 270 상한, 소프트웨어 overhead로 180 |
| 135M | HF PyTorch CPU(bf16/fp32) | 1,500 | 25 | docs/18 §8.4의 중간 가정과 같은 값 |
| 360M | llama.cpp Q8_0 | 770 | 80 | pp: 36 × (6.74 / 0.315) = 770. tg: 39 ÷ 0.38 = 100 상한 |
| 360M | HF | 500 | 12 | 근거 없는 어림(135M과 1.7B 사이 보간) |
| 1.7B | llama.cpp Q4_0 | 150 | 30 | pp: 36 × (6.74 / 1.61) = 150. tg: 39 ÷ 1.0 = 39 상한 |
| 1.7B | HF | 150 | 3 | docs/18 §8.4의 중간 가정과 같은 값. 내 상한 계산(bf16 3.4GB 기준 약 11 token/s)보다 낮다: 보수적 |

호출 1회(입력 n token + 출력 40 token + 고정 지연 0.05초)의 시간(어림, 낮게/높게 = 속도 ×1.5 / ×0.5):

| 모델 | backend | n=2K | n=8K |
|---|---|---|---|
| 135M | llama.cpp | 1.4초 (0.7~2.1) | 8.3초 |
| 135M | HF | 3.4초 (1.7~5.1) | 13.9초 |
| 360M | llama.cpp | 3.7초 (1.9~5.5) | 19.1초 |
| 360M | HF | 8.2초 | 31.9초 |
| 1.7B | llama.cpp | 15.5초 (7.8~23.3) | 67.7초 |
| 1.7B | HF | 27.5초 | 79.7초 |

docs/18 §8.4와의 대조: 7,000 token 입력, 135M HF CPU는 docs 0.04/0.08/0.19분(2.4/4.8/11초), 내 어림 약 5~6초. 1.7B HF는 docs 0.4/0.8/1.9분(24/48/114초), 내 어림 약 54초. 같은 크기다.

### E4-4. P0 같은 기반 층의 실행 행렬 하나의 벽시계 (세계 20 × arm 6 × 질문 40, 분량 3단계)

식: 세계 하나 · arm 하나의 시간 = 투입 구간(호출 수 × 호출 시간) + 40 × 질문당 호출 시간. 호출 profile은 docs/18 §8.3을 그대로 썼다(조각 100 token, 질문 200 token, 답 40 token). arm 6개 = base, ctx-full, ctx-compact, rag, agent, np0(docs/15의 핵심 6 arm과 같은 이름). 분량: in = 2,100 token(0.25W), near = 7,000(0.85W), over = 32,768(4W, base). W = 8,192(ctx-full의 over는 「불가」로 제외). 임베딩 호출 0.08초/조각(근거 없는 어림). prefix 캐시는 넣지 않았다(보수적).

| 모델 | backend | 세계당 6 arm 합(분): in / near / over | 20 세계 × 3 단계 합계(시간): 빠름 / 기준 / 느림 |
|---|---|---|---|
| 135M | llama.cpp | 13.8 / 18.9 / 22.0 | 12.4 / 18.2 / 35.8 |
| 135M | HF | 41.8 / 52.6 / 73.8 | 37.6 / 56.1 / 111.5 |
| 360M | llama.cpp | 34.3 / 45.7 / 52.9 | 29.8 / 44.3 / 87.9 |
| 360M | HF | 94.9 / 119 / 164 | 84.2 / 126 / 251 |
| 1.7B | llama.cpp | 136 / 176 / 204 | 115 / 172 / 344 |
| 1.7B | HF | 335 / 406 / 596 | 297 / 446 / 891 |

(빠름 / 기준 / 느림 = 처리량 ×1.5 / ×1 / ×0.5.)

arm별(near 단계, 세계 1개, 분): 135M llama.cpp — base 0.2, ctx-full 4.7, ctx-compact 0.6, rag 0.7, agent 10.2, np0 2.4. 1.7B llama.cpp — base 1.8, ctx-full 40.0, ctx-compact 5.9, rag 5.6, agent 100.5, np0 22.6.

읽는 법과 보정:

- agent가 합의 절반이다. 135M에서 agent를 「해당 없음」으로 두면(docs/18 §6.3의 가정) 135M 행은 약 절반이 된다(llama.cpp 기준 약 9~10시간).
- ctx-full은 prefix 캐시를 쓰면 질문 40개가 D의 처리를 공유한다. 135M near 기준 세계당 4.7분이 약 10초 + 40 × 0.15초 = 약 0.3분으로 준다(어림). 단 캐시를 쓰면 같은 CLI·session 프로토콜 동등성 문제가 따른다(docs/15 OPEN-11).
- docs/15 §6.4의 host gate(세계 1개 규모, 세 층 합 P50 28.6시간)와의 대조: 135M 층 P50 0.87시간. 세계 20개로 곱하면 약 17시간으로 내 llama.cpp 18.2시간과 일치한다(HF는 56시간으로 3배 크다: docs/15는 HF CPU 처리량을 입력 1,500 / 출력 25 token/s로 두었고 내 HF 값도 같지만 질문 수 40(docs 24)과 세션 투입 구간의 호출 수가 다르다).
- 결론(제안): (1) host gate에서 135M 층은 llama.cpp(GGUF)로 하면 하룻밤에 끝난다. (2) 1.7B 층은 host에서 172시간(1주일)이라 gate의 「world 크기와 질문 수를 줄이는」 절삭(docs/18 §8.4)이 필수다. (3) 1.7B 층의 대량 readout은 노트북 GPU에서 한다: bf16 3.4GB는 12GB에 들어가고, 입력 2K 호출이 GPU에서 약 1\~3초(prefill ≈ 3.2 GFLOP × 2K ÷ 15 TFLOPS ≈ 0.4초 + decode 40 × 25ms ≈ 1초; 근거 없는 어림)라 host의 약 15초 대비 5\~10배 빠르다. docs/15 §6.4가 runcrate에 둔 「층 (ii) 1.7B급 dev·sealed」(USD 약 300 중 일부)를 노트북 GPU로 옮길 수 있다. 단 gate는 host에서 재현돼야 한다는 규칙(docs/15 §5.1)은 그대로이므로 host에서는 부분집합으로 돈다. 이 대안은 계획 작성자 결정 사항이다.

## E5. 로컬 실행의 재현성 통제 (제안)

### E5-1. 환경 고정

- Python과 의존성: uv로 하나의 lock 파일(uv.lock)을 만들고 host·노트북이 같은 lock을 쓴다. Python 3.12.x, torch 2.9.1(host는 +cpu, 노트북은 +cu128), transformers 4.57.6, safetensors 0.6.2를 후보로 둔다(Melete 기록이 같은 조합을 노트북에서 썼음: torch 2.9.1+cu128, Python 3.12.3, transformers 4.57.6; host는 Python 3.14.3 + torch 2.9.1+cpu로 달랐음 → 이번에는 Python 버전을 맞추는 것이 낫다). torch 휠은 CPU/CUDA 변종이 다르므로 lock에 변종별 hash를 남긴다. lock 파일 sha256을 manifest에 기록한다. 설치는 이번에 하지 않았다.
- 코드: git commit hash와 working tree가 깨끗한지(dirty 여부 + diff hash)를 기록한다. 깨끗하지 않으면 실행을 거부하거나 INVALID로 표시한다.
- 모델: HF revision(commit sha, §E1-4)과 safetensors 파일 sha256, tokenizer 파일 sha256(받은 뒤), chat template 문자열 sha256, special token 표를 manifest에 넣는다. 로드 때 revision을 명시(`revision=` 고정)하고 `local_files_only`로 고쳐 네트워크로 바뀌지 않게 한다. GGUF는 파일 sha256, 양자화 종류, 변환 도구 버전을 기록한다(변환 때 쓴 llama.cpp commit도).
- 가중치 불변: 세션 전후 가중치 hash 같음을 검사한다(docs/18 §6.4와 같음).
- 환경 변수·flag: PYTHONHASHSEED=0, CUBLAS_WORKSPACE_CONFIG=:4096:8(CUDA), OMP_NUM_THREADS·MKL_NUM_THREADS를 명시, TOKENIZERS_PARALLELISM=false. 모두 manifest에 기록.

### E5-2. PyTorch 결정성과 그 한계 (공식 문서, 공개 페이지 https://docs.pytorch.org/docs/2.9/notes/randomness.html)

- 공식 서술: 「PyTorch release, 개별 commit, 다른 platform 사이에서 완전히 재현되는 결과는 보장되지 않는다.」 「같은 seed에서도 CPU와 GPU 실행 결과는 재현되지 않을 수 있다.」
- 설정: torch.manual_seed(0)가 CPU·CUDA RNG를 모두 seed한다. python random.seed, numpy.random.seed도 따로 해야 한다. torch.use_deterministic_algorithms(True)는 가능한 곳에서 결정적 알고리즘을 쓰고 대안이 없는 비결정 연산에서는 오류를 던진다(예: CUDA index_add_). CUDA 10.2 이상은 CUBLAS_WORKSPACE_CONFIG 설정이 필요하다(값은 문서가 CUDA 문서에 위임; 일반적으로 :4096:8 또는 :16:8이 쓰인다 — 이 값은 2차 지식, 미확인). cudnn.benchmark=False가 알고리즘 선택을 결정적으로 만든다. 결정적 연산은 느릴 수 있다고 문서가 경고한다.
- DataLoader: worker_init_fn과 torch.Generator로 worker seed를 고정해야 한다.
- CPU 스레드 수: 문서에 언급이 없다(명시 없음). 일반적으로 reduction 순서가 스레드 분할에 따라 달라져 부동소수점 결과가 바뀔 수 있다(내 지식, 미확인). 따라서 스레드 수를 manifest에 넣고 비교 실험에서 고정한다.
- 배치 구성: 같은 입력이라도 batch size·padding·시퀀스 길이가 다르면 행렬곱 모양이 바뀌어 결과가 달라질 수 있다(내 지식, 실측으로 확인할 것). harness는 질문을 배치로 묶는 방식(docs/15의 q_batch)을 바꿀 때마다 결과 동등성을 시험해야 한다(docs/09 D-74와 같은 요구).
- llama.cpp: 같은 binary·같은 thread 수·같은 batch에서는 결정적이라고 일반적으로 알려져 있으나 이 조사에서 공식 문서를 확인하지 않았다(미확인). 스레드 수를 바꾸면 달라질 수 있다.
- 한계 정리: (a) 같은 장치·같은 환경·같은 batch 구성이면 bitwise 재현을 목표로 한다. (b) CPU↔GPU는 bitwise를 약속하지 않는다. (c) 아카이브 사례: Melete J1에서 host CPU(Python 3.14.3, Torch 2.9.1+cpu)가 GPU(Python 3.12.3, Torch 2.9.1+cu128)의 예측을 재현할 때 확률 차이 최대 1.37e-6(448개 중 2개가 1e-6 초과)이고 판단 범주는 모두 같았다(docs/15 §7.4 인용).

### E5-3. seed의 범위 (제안; 별도 필드로 나눠 기록)

| seed | 무엇을 제어하나 | 비고 |
|---|---|---|
| world_seed | 세계 생성기, 정보 D·질문 Q의 생성과 분할(train/dev/sealed는 서로 겹치지 않는 seed 대역) | 생성 결과의 hash를 같이 기록 |
| init_seed | 새 모듈(기억 모듈, LoRA)의 초기화. 함수 보존 초기화(B_j=0)면 영향이 작다 | 초기화 분포와 함께 |
| order_seed | 학습 data의 순서·마이크로 배치 구성 | DataLoader generator |
| sample_seed | 학습·평가 중 sampling(평가는 greedy라 해당 없음. 학습 중 dropout 등) | 평가에서는 greedy 고정이라 없어야 한다 |
| harness_seed | 질문 순서, 세션 순서, bootstrap | 결과 해석에서 분리 |

Dodge 2020(본문 일부 §4)은 weight init 변동과 data order 변동이 비슷한 크기이고 둘을 따로 제어해야 한다고 보고한다(Table 3: 기대 표준편차 WI 0.058\~0.090, DO 0.059\~0.095, 전체 0.061\~0.101; 작은 data 3종, SST는 0.0028). 따라서 init_seed와 order_seed를 같이 묶어 하나의 「seed」로 부르지 않는다.

### E5-4. decode 설정과 형식

- greedy(temperature=0, top_k=1, 반복 억제 없음). 최대 출력 token과 종료 조건을 arm별로 고정. 반복 억제나 presence penalty를 쓰면 manifest에 넣는다. Qwen3는 enable_thinking=False, 평가용 prompt 템플릿은 모델 카드 템플릿이 아닌 harness 템플릿을 쓰면 hash를 따로 기록한다.
- 양자화 파일: 양자화 종류(Q8_0·Q4_0 등)가 결과를 바꾼다. 같은 비교 안에서는 하나의 양자화만 쓴다.

### E5-5. 실행 manifest 필드(제안; docs/07 §5 bundle manifest와의 관계는 §E10)

run_id, 상위 run_id(재개·재실행 시), 시작·종료 시각(UTC), 의도(가설 id, 판정 기준 봉인 id), 코드 commit·dirty hash, lock 파일 hash, 장치(CPU 모델, GPU 모델·driver·CUDA·compute capability, 스레드 수·고정 코어), torch·transformers·llama.cpp 버전, flag·환경 변수, 모델 id·revision·파일 hash·dtype·양자화, tokenizer·template hash, seed 5종, 데이터 생성기 버전·세계 hash·분할 id, decode 설정, harness 설정(batch 구성, q_batch, chunk 크기, 최대 context W), arm·군·체크포인트 id, 예산(token·step·FLOPs 추정), 입력 파일 hash 목록, 출력 파일 hash 목록, 종료 상태(OK/INVALID/FAILED 이유), 호스트 상태(load average, PSI 값, MemAvailable, GPU 클럭·온도 요약).

### E5-6. 결과와 원시 출력의 보존

- 원시 출력: 질문별 입력 prompt hash, 출력 token id, 디코딩된 문자열, 상위 5개 log-prob, 호출별 입력·출력 token 수, 호출별 시간. 모든 logits 덤프는 하지 않는다(용량).
- 채점은 원시 출력을 읽는 독립 단계로 두어 같은 원시 출력에서 다시 채점할 수 있게 한다.
- 결과표는 원시 출력과 manifest에서만 만든다(E10).

### E5-7. 같은 실행을 두 번 돌려 잡음 수준 ν를 재는 절차(제안)

1. 같은 manifest(같은 seed·같은 장치·같은 스레드)로 2회 실행 → 출력 token id와 상위 log-prob를 비교. 같으면 결정적(ν=0), 다르면 차이를 기록.
2. (스레드 수 8→16, 고정 코어 해제, batch 구성 변경) 한 요인씩 바꿔 반복 → 판정 일치율과 |Δ log-prob| 최댓값·분위를 요인별로 기록.
3. 장치를 바꾸는 복원(노트북 GPU 학습 → host CPU 재현)은 같은 입력에서 정확도 차이와 log-prob 차이를 따로 재서 장치 허용오차 표를 만든다(§E6-3).
4. seed를 바꾼 반복(init_seed, order_seed)은 ν와 구분해 「학습 변동」으로 보고한다.

ν는 허용오차의 하한이다. 허용오차는 ν보다 작게 약속하지 않는다(docs/18 §6.4의 규칙과 같다).

### E5-8. 시간 측정의 통제(공유 host)

- 측정 단위: 호출별 time.perf_counter(monotonic). 한 호출이 아니라 세션 전체 e2e와 두 구간(투입, 과제)을 따로(docs/20 D-53 가정).
- 통제: 실행 전·후에 /proc/pressure(cpu·memory), MemAvailable, load average를 기록하고 값이 임계(예: some avg10 > 0.1 또는 MemAvailable < 8GB)를 넘으면 그 구간에 「오염」 표시. CPU 0~7(물리 코어)에 고정. 같은 실행의 반복(최소 3회, 중앙값과 최소·최대)을 기본으로 한다. 시작 직후 warmup 1회는 버린다.
- 보정 실행: 일정 간격마다 고정 microbenchmark(예: 135M 모델로 2K token prefill 5회)를 돌려 host 속도의 흔들림을 기록한다. 보정 값으로 나눈 「정규화 시간」을 원시 시간과 함께 보고한다(둘 다 낸다).
- 시간을 보조 지표로 두는 안의 타당성(내 판단): (+) 호출 수·입력/출력 token 수·호출별 context 길이는 결정적이고 장치와 무관하다. 공유 host에서 시간은 잡음이 크다. (−) CORE-3c가 e2e 시간을 사용자 지정 값으로 명시한다. Melete의 투입 중 쓰기(순차 chunk 갱신)·Sleep·내리기·올리기는 token 수로 포착되지 않는 지연이다. 같은 token 수라도 prefill과 decode의 시간이 다르다(§E4: prefill 2,300 대 decode 180 token/s). 그러므로 「주 지표 = 호출·token·FLOPs 추정(결정적), 시간 = 같은 장치·같은 조건에서 통제한 값을 함께 보고하되 비교 결론은 두 가지가 일치할 때만 쓴다」가 타당하다. 시간만으로 군 사이의 우열을 결론짓지 않는다(제안; D-53과 연결).

## E6. 노트북 원격 실행의 운영 (제안; 노트북 접속 없이 문서만 읽고 쓴 절차)

### E6-1. 사실(아카이브)

- Windows notebook(로그인 사용자는 Windows 계정)에 pinned SSH로 접속한 뒤 WSL2 Ubuntu-24.04의 ext4 home에서 작업했다(Melete 2026-10-09 기록). 기본 WSL distro·Windows display driver는 바꾸지 않았다. GPU RTX 5070 Ti Laptop 12227MiB, driver 591.97, torch 2.9.1+cu128, Python 3.12.3, compute capability 12.0(sm_120).
- 같은 기록에서 작은 그래프 학습은 CPU 1.991초 대 CUDA 4.952초로 GPU가 느렸다(kernel launch·동기화·Python loop). GPU 이득은 모델·배치가 충분히 클 때만 기대한다.
- 이 조사에서 확인하지 못한 것: 노트북 RAM, 전력 제한(TGP), 절전 설정, WSL 메모리 한도(.wslconfig), 노트북 디스크 여유(미확인; T04 시작 전에 읽기 전용으로 확인해야 한다).

### E6-2. SSH가 끊겨도 학습이 이어지게 하는 방법

- WSL2는 유휴 상태가 되면 distro가 내려갈 수 있다. Microsoft Q&A·GitHub 이슈(2차 출처)는 (a) 살아 있는 장기 프로세스가 필요하고 (b) vmIdleTimeout 설정만으로는 신뢰하기 어렵다고 보고한다(.wslconfig vmIdleTimeout 값이 효과가 없다는 보고가 있고 WSL 버전 2.5.7 이후 사례도 있다). 버전마다 동작이 다르므로 노트북의 WSL 버전에서 시험해야 한다(미확인).
- 절차(제안): ① WSL 안에서 systemd 사용자 서비스(systemd-run --user --unit=fcl-train) 또는 tmux 세션에서 학습을 띄운다. ② 같은 distro 안에 keepalive(`nohup sleep infinity &`)를 별도로 둔다. ③ Windows 쪽 .wslconfig에 vmIdleTimeout=-1을 넣되 이것에 의존하지 않는다. ④ Windows 전원 계획: AC 연결 시 절전·최대 절전 없음, 덮개를 닫아도 계속 실행(노트북 설정; 사용자만 바꿀 수 있다). ⑤ 시작 전 점검: nvidia-smi 클럭·온도, 사용 가능 VRAM, 디스크 여유. 학습 중 60초 간격으로 GPU 클럭·전력·온도·메모리를 로그에 남겨 열 제한(throttling)을 사후 판정한다(laptop GPU는 지속 부하에서 클럭이 낮아질 수 있다: 내 판단, 미확인).
- 연결 단절 시험: 학습을 시작한 뒤 SSH 세션을 일부러 끊고 5분 뒤 다시 붙어 진행·로그를 확인하는 시험을 첫 spike에 넣는다.
- 작업 단위(unit): 한 unit = (arm, seed) 하나. unit은 입력(manifest)이 같으면 같은 결과를 내며, 끝났을 때 DONE 표식 파일에 출력 hash를 쓴다. 러너는 DONE이 있는 unit을 건너뛴다(idempotent). 러너는 큐 파일(unit 목록)을 읽고 한 번에 하나씩 직렬로 돈다.

### E6-3. checkpoint 간격과 재개 검증

- 간격: 15분 또는 500 step 중 먼저 오는 것(docs/15 §7.2의 클라우드 N = 15분과 같은 값; 노트북은 끊김 위험이 더 크다고 보고 유지). 135M 모듈+Adam 약 127MB, 360M 약 354MB, 1.7B 약 1.6GB(모듈 파라미터 fp32 + Adam 12B/param; docs/15 §7.2의 130MB와 일치).
- 쓰기: 임시 파일에 쓰고 fsync 후 이름 바꾸기(atomic), 같은 디렉터리에 sha256과 step을 적은 작은 json을 같이 둔다. 쓰다 죽으면 임시 파일은 무시한다.
- 재개에 저장할 것: 모듈·optimizer·scheduler·GradScaler(해당 시)·torch CPU/CUDA RNG 상태·python/numpy RNG·data order 위치(몇 번째 마이크로 배치까지)·누적 gradient 상태(step 경계에서만 저장해 필요 없게 한다)·지금까지의 token·FLOPs 장부.
- 재개 검증 시험(첫 spike에 넣는다): R1) 200 step 연속 실행 대 100 step 후 재개하여 100 step 더. 같은 장치·결정성 설정이면 loss 곡선과 최종 가중치 hash가 같아야 한다(bitwise). 같지 않으면 원인(RNG 상태 누락, data order 누락, 비결정 연산)을 찾는다. R2) 쓰는 도중 프로세스를 kill -9 해도 직전 checkpoint에서 재개된다. R3) 재개한 run의 manifest는 상위 run_id를 가진다.
- host로 가져와 종료 gate를 재현하는 절차: ① 노트북에서 checkpoint와 sha256 목록을 만든다. ② rsync(-c --partial, SSH)로 host로 가져오고 sha256을 다시 대조한다. ③ host에서 같은 manifest의 평가 단계만 실행한다(CPU, fp32 또는 bf16). ④ 노트북에서 계산한 같은 세션의 log-prob와 비교해 장치 허용오차 표(아래)를 채운다.
- 장치 차이의 허용오차(자리표시 값; ν는 §E5-7로 잰 뒤 결정):

| 층 | 비교 | 기준 |
|---|---|---|
| L0 | 같은 장치·같은 환경 재실행 | 출력 token id 완전 일치, log-prob bitwise 또는 ≤ ν_same |
| L1 | 같은 장치, 스레드·batch 구성만 다름 | 판정(정답 여부) 일치율 ≥ 99.9%(자리표시), max &#124;Δ log-prob&#124; ≤ 1e-4(자리표시) |
| L2 | CPU(fp32) ↔ GPU(fp32) | 판정 일치율 ≥ 99.5%(자리표시), max &#124;Δ log-prob&#124; ≤ 1e-3(자리표시). Melete J1의 fp32 소형 모델 사례: 최대 1.37e-6, 범주 100% 일치 |
| L3 | bf16 ↔ fp32 또는 GPU bf16 ↔ CPU | 판정 일치율만 약속, 값은 측정 후. bf16은 가수부가 8bit라 log-prob 차이가 크고 근접 후보에서 판정이 뒤집힐 수 있다(내 판단) |

종료 gate의 재시작 동등(docs/09 P1-T10)은 L0(같은 장치)에서 한다. 장치 사이는 L2를 기준으로 삼는다(docs/15 OPEN-12의 답 제안).

- 디스크: host 루트 여유 70GB(93% 사용 중). 상한 제안: 저장소 추적 파일(manifest·ledger·결과표·작은 json) 한 phase당 50MB 이하. 큰 산출물(checkpoint, 원시 출력)은 보조 HDD(여유 3.3TB)에 두고 저장소에는 hash와 경로 규칙만 둔다. P1 학습 checkpoint는 18 run × (최종 모듈 42MB + best 42MB) ≈ 1.5GB, 진행 중 롤링 2개 × 127MB는 run이 끝나면 지운다. 평가 원시 출력은 세션 2,160개 × 약 0.2MB ≈ 0.5GB(압축 전). host 루트에 두는 것은 한 phase 합계 5GB 이하로 한다.

## E7. 학습 실험의 통제 관행

### E7-1. 세 군의 예산을 무엇으로 맞출 것인가

문헌의 관행(저자 보고)

- Prabhu et al. 2023(본문 일부 §2.2, 부록 C; 코드 github.com/drimpossible/BudgetCL): 예산 C를 wall-clock이 아니라 「학습 iteration 수」로 정의한다. 이유는 hardware 의존과 구현 비효율을 피하기 위해서다. 추가 계산이 있는 방법은 같은 총량으로 환산한다: 전방 1회 비용 = 후방 1회의 1/2로 두고, teacher 전방이 필요한 distillation은 iteration을 2/3로, 샘플 선택에 전방이 필요한 방법은 1/2로 줄여 예산을 맞춘다(부록 C). 결과: 예산을 맞추면 단순 replay 기준선(Naive)을 이기는 복잡한 CL 방법이 없었다(초록·§4). seed 수는 읽은 범위에서 명시 없음.
- Biderman et al. 2024(본문 일부 §3~§4, 부록 A; 코드 github.com/danbider/lora-tradeoffs): 방법 사이를 같은 data 양(token 수 또는 epoch 수)에서 비교하되 단일 점이 아니라 학습량을 바꾼 곡선(learning–forgetting Pareto)으로 비교한다. 방법마다 learning rate sweep을 따로 하는 것이 결정적이라고 보고한다(§4.1). LoRA는 모든 선형 모듈(7개)에 α=2r로 한 설정이다. 망각 지표는 HellaSwag·ARC-Challenge·Winogrande 평균(logit 기반 다지선다, 생성 없음; §3.3).
- Dodge et al. 2020(본문 일부 §3~§5): 같은 설정에서 seed만 바꿔도 결과가 크게 흔들린다. 최고 seed만 보고하는 것은 오해를 부른다(Table 1). 모델 사이 비교는 「예산 x개 모델을 학습했을 때의 기대 최고 검증 성능」 곡선으로 하자는 제안(expected validation performance, Dodge 2019를 인용)과 평가를 자주 하는 것(에폭당 10회)이 낫다는 권고.

권고(제안): 두 축으로 맞춘다.

| 축 | 맞출 값 | 이유 |
|---|---|---|
| 계산량 | 학습 + 추론 중 쓰기 + Sleep을 합친 전방 등가 FLOPs(전방 2N_eff, 입력 gradient 2N_eff, 가중치 gradient 2N_eff 로 센다; Prabhu의 전방 = 후방/2 환산과 같은 방향) | 군마다 한 일이 달라(미세조정, 갱신 module, Sleep replay) iteration·step 수로는 비교가 안 된다 |
| 추가 학습 가능 파라미터 | Transformer 미세조정 arm의 LoRA rank를 Melete의 N_new(135M 기준 약 10.6M)와 맞춘다(rank r이 아니라 파라미터 수로) | 용량 차이가 결과가 되는 것을 막는다 |

보조로 보고하는 것(맞추지 않음): 본 token 수(데이터 노출량), 갱신 step 수, 벽시계. 본 token 수는 TR-1A에서 같은 D를 같은 횟수(epoch)로 보게 해서 같게 한다(docs/20 §5.3의 장부 계약과 같은 방향).

논리적 주의: 계산량을 맞춰도 test-time 쓰기 계산(추론 중 online 갱신)은 TR-1B에서 별도로 잰다(docs/20 §5.2의 5값). 배포 전 학습 예산(TR-1A)과 추론 중 비용(TR-1B)을 한 숫자로 합치지 않는다(제안).

### E7-2. seed 수

- 문헌: Dodge 2020은 작은 data에서 625회(N=25 × 25) 실험으로 표준편차 0.06~0.10을 보고했다(SST는 0.003). 큰 data에서는 변동이 작다. 즉 평가 문항 수가 작고 학습이 불안정할수록 seed가 많이 필요하다.
- 우리 계획(제안): 학습 seed 3개(기준)는 문헌 기준으로 매우 적다. 따라서 (1) 평가의 복제 단위를 seed가 아니라 세계(world)로 삼아 세계 20~80개에 대한 bootstrap 신뢰구간을 주 불확실성으로 쓴다. (2) 학습 seed는 per-seed 값을 모두 보고하고 군 사이 차이는 같은 세계에서의 쌍 차이(paired)로 계산한다. (3) 3 seed의 차이 신뢰구간이 0을 포함하면 seed를 5개로 늘려 다시 판단한다(단계 gate; 늘릴 비용은 §E8에서 학습 시간 기준 +67%). (4) p값·유의성 문구는 3 seed에서 쓰지 않는다(docs/09 §3 등급 상한과 함께 맞춘다).

### E7-3. 조기 종료와 checkpoint 선택은 개발 자료로만

- 규칙(제안): 선택(조기 종료, learning rate, checkpoint, 임계값)은 dev 세계의 지표로만 한다. sealed 세계는 선택이 끝난 뒤 한 번만 평가한다. 조기 종료 기준(patience, 평가 간격, 어떤 지표)은 학습 전에 manifest에 봉인한다. dev 평가는 N step마다 하고(Dodge의 권고: 자주 평가), 선택한 checkpoint id를 sealed 평가 manifest에 적는다. 같은 dev 세계를 반복해 쓰면 dev 과적합이 생기므로 dev 세계 묶음을 두 개(dev-A: 학습 중 선택, dev-B: 최종 후보 비교)로 나눈다.
- 근거: Dodge 2020 Figure 1은 평가를 더 자주 하면 「기대 검증 성능」이 올라간다고 보고한다. 이는 검증 자료로 최고점을 고르는 효과이므로 검증 자료와 최종 보고 자료를 분리해야 한다는 뜻이다.

### E7-4. 원능력 보존 probe 묶음 (소형 모델용, 가벼운 것; 제안)

| probe | 구성 | 크기 | 비용(어림) |
|---|---|---|---|
| P-ppl | 일반 영어 held-out text perplexity 2종(예: 교육용 웹 텍스트 표본, 위키 표본), 2,048 token 창 | 각 20만 token | 135M host CPU 약 2\~4분(prefill 1,500\~2,300 t/s), GPU는 수 초 |
| P-mc | logit 기반 다지선다 3종: HellaSwag·ARC-Challenge·Winogrande(Biderman 2024의 망각 지표와 같은 3종), 각 500문항 부분 표본 | 문항 1,500 × 선택지 약 4 × 약 100 token = 약 60만 token | host 약 5~7분 |
| P-if | 형식 유지 시험: IFEval 형식 규칙을 일부 가져온 합성 지시 100개(카드는 IFEval 평균을 보고; 전체 541문항의 생성 비용이 크므로 부분) | 100 × 출력 100 token | host 약 5분(HF 25 t/s로 100 × 100/25 = 400초) |
| P-nonworld | 세계와 무관한 상식 질문 100개의 base arm 정확도(정보 누수·오염 점검) | 100 | 1분 |
| P-fmt | prompt 템플릿 준수(종료 token, 형식 JSON) 비율 | 100 | 1분 |

보고: 모든 값을 기반 모델(학습 전)과 같은 코드·같은 문항으로 잰 값에 대한 차이 Δ로 보고한다. 문항 단위 표준오차는 sqrt(p(1−p)/n): n=500, p=0.5에서 2.2%p, 95% 구간 ±4.4%p. 따라서 이 묶음은 4%p 이상의 망각만 검출한다. 더 작은 변화를 보려면 문항을 늘리거나 perplexity(연속값)를 본다. 135M base의 MMLU(cloze)가 31.5로 무작위에 가까우므로 MMLU는 probe에서 제외한다(변화가 보이지 않는다). 임계값은 자리표시자(예: ppl 상승 ≤ 5%, P-mc 평균 하락 ≤ 3%p)로 두고 dev에서 정한다.

### E7-5. 학습 recipe의 통제 관행(Biderman 2024 근거 + 제안)

- 군마다 learning rate를 따로 sweep한다(같은 값으로 맞추지 않는다). sweep 범위는 manifest에 봉인한다. 같은 sweep 예산(시도 횟수)을 군에 같게 준다.
- 최적화기·weight decay·schedule의 종류는 같게 하고 값은 군별로 튜닝한다.

## E8. P1의 계산 규모 재어림 (무료 장비, 노트북 GPU)

가정(과제 지시문): 기반 135M·360M 고정. 빠른 가중치 모듈과 읽기·쓰기 경로만 학습. 학습 token 5천만 / 1.5억 / 5억. checkpoint 묶음 × seed 3. 평가: 세계 20 × arm 12 × 분량 3단계, 세션마다 조각 투입(조각마다 forward 1~2회와 작은 갱신)과 질문 40개.

내 선택: checkpoint 묶음 = 6(docs/15 n_ckpt 중앙값) → 학습 run = 6 × 3 = 18. 안쪽 갱신은 chunk 256 token. 평가 arm 12개는 모두 쓰기가 있는 세션으로 센다(보수적; Transformer arm은 실제로는 더 싸다). 시간 기준은 §E3-3의 (다) 실효 token/s.

### E8-1. 학습 벽시계 (노트북, 시간 h, 18 run; 계산 스크립트)

1차 근사(안쪽 gradient detach):

| 모델 | 학습 token | 빠름 | 기준 | 느림 |
|---|---|---|---|---|
| 135M (실효 token/s 43.0K / 16.8K / 4.5K) | 5천만 | 5.8 | 14.9 | 55.9 |
| 135M | 1.5억 | 17.5 | 44.7 | 167.8 |
| 135M | 5억 | 58.2 | 149.1 | 559.3 |
| 360M (20.8K / 8.5K / 2.3K) | 5천만 | 12.0 | 29.5 | 108.0 |
| 360M | 1.5억 | 36.1 | 88.4 | 324.0 |
| 360M | 5억 | 120.4 | 294.6 | 1,080 |

2차 미분(실효 135M 34.9K / 11.2K / 3.0K; 360M 16.9K / 5.7K / 1.5K): 135M 1.5억 token = 21.5 / 67.1 / 251.7시간, 360M 1.5억 token = 44.4 / 132.6 / 486시간(5천만·5억은 같은 비례).

낮게 / 기준 / 높게 요약(학습, 135M, 1차 근사): 낮게 = 5천만 token × 빠름 속도 = 약 6시간, 기준 = 1.5억 token × 기준 속도 = 약 45시간, 높게 = 5억 token × 느림 속도 = 약 559시간(세 가정을 모두 나쁜 쪽으로 겹친 값이라 현실적 상한이 아니다; 5억 token × 기준 속도는 149시간). 360M: 약 12 / 88 / 1,080시간.

### E8-2. 평가 벽시계 (노트북, 2,160 세션 = 세계 20 × arm 12 × 분량 3 × seed 3)

식: 세션 시간 = 투입 + 질문 + Sleep. 투입 = (D/256) × (1.5 × 256 × t_pre_tok + t_write), 질문 = 40 × (200 × t_pre_tok + 40 × t_dec) / q_batch, Sleep = D × sleep_ep ÷ 실효 학습 token/s × 0.5(arm의 절반만 Sleep이 있다고 둠). D = 2,100 / 7,000 / 32,768(over는 낮게 2W, 높게 8W). 낮게 / 기준 / 높게: t_dec = 10 / 20 / 35 ms(HF eager 소형 모델 batch=1은 launch 지배라 CUDA graph 없이는 20~35ms; docs/15의 t_call_ms 낙관 8ms는 CUDA graph 가정), t_pre_tok = 1/6000 / 1/3000 / 1/1500 초(135M; 360M은 2.6배), t_write = 25 / 60 / 150 ms, q_batch = 12 / 4 / 1, sleep_ep = 2 / 5 / 15.

| 모델 | 낮게 | 기준 | 높게 |
|---|---|---|---|
| 135M | 2.8시간 | 12.6시간 | 85.5시간 |
| 360M | 5.3시간 | 22.2시간 | 143.8시간 |

세션당 평균: 135M 기준 약 21초(= 12.6 × 3600 / 2,160).

### E8-3. 합계(노트북 점유 시간)

| 모델 | 낮게 | 기준 | 높게 |
|---|---|---|---|
| 135M, 1차 근사 | 학습 5.8 + 평가 2.8 = 약 9시간 | 44.7 + 12.6 = 약 57시간 | 559 + 85.5 = 약 645시간(겹친 값) |
| 360M, 1차 근사 | 12.0 + 5.3 = 약 17시간 | 88.4 + 22.2 = 약 111시간 | 1,080 + 144 = 약 1,224시간(겹친 값) |
| 135M, 2차 미분 | 약 10시간 | 67.1 + 12.6 = 약 80시간 | — |

### E8-4. docs/15 §6.5와 대조

| 항목 | docs/15 (135M급 노트북 대안, P50) | 이 조사(기준) | 차이의 이유 |
|---|---|---|---|
| 학습 | 55.0시간 = checkpoint 6 × seed 5 × 1.5억 token(4.5e9 token) ÷ 22.7K token/s | 44.7시간 = 6 × 3 × 1.5억(2.7e9 token) ÷ 16.8K token/s | seed 3 대 5(0.6배), 유효 token/s는 내가 25% 낮다(1.0 ÷ 0.74). 곱하면 44.7 ÷ 55 = 0.81 |
| 평가(dev + sealed) | dev 5.63 + sealed 26.8 = 32.4시간 | 12.6시간 | docs/15: 9 arm × seed 5 × sealed 세계 80 × 3 단계 = 10,800 세션(sealed) + dev. 나: 2,160 세션. 세션당 시간은 docs 약 9초, 나 약 21초(질문 40개 대 24개, q_batch 4 동일, decode 20ms) |
| 합계 | 약 87.4시간 | 약 57시간 | 위 두 가지. 세션 수는 단계 gate에서 늘릴 수 있다 |
| 가장 큰 가정 | p1_tok (4천만 / 1.5억 / 6억) | 5천만 / 1.5억 / 5억 | 두 계획 값은 같은 범위이고 근거 없는 어림이다 |

공개 retrofit 사례(근거 한 점): Titan-Llama(Pan·Behrouz 2026, 저장소 catalog A04, 본문 일부 부록 A)는 Llama-3.2-1B-Instruct의 앞 4개 층에 기억 모듈(trainable 17.23M)을 붙이고 FineWeb 10억 token(최대 시퀀스 16K, 배치 64 ≈ 100만 token/배치)으로 학습한 뒤 SFT를 한다. 학습 하드웨어는 읽은 범위에서 명시 없음(추론 benchmark는 A100 80GB). 그러므로 p1_tok 5억은 공개 사례의 절반이고 1.5억은 1/7이다. 우리 목표(소형 모델, 합성 세계)는 data 분포가 훨씬 좁아 같은 token이 필요하다고 보기 어렵지만, 이 값이 근거 있는 하한은 아니다(근거 없는 어림).

### E8-5. 가장 민감한 가정(제안; 실측 우선순위)

1. 노트북의 유효 TFLOPS(8\~25 TFLOPS: 3배 범위). 2. 모듈의 순차 쓰기 overhead 계수(1.3\~4.0, 2차는 1.6\~6.0). 3. 학습 token 5천만\~5억(10배). 4. q_batch(1\~12)와 t_dec(10\~35ms). 이 순서로 P1-T04 microbenchmark 설계에 넣는다.

## E9. 클라우드가 꼭 필요한 경우 (금액은 docs/15를 가리키기만 함; 가격을 새로 조회하지 않았고 runcrate를 부르지 않았다)

| 경우 | 왜 노트북·host로 안 되나 | 최소 사양(내 메모리 표 기준) | 금액 위치 |
|---|---|---|---|
| 1.7B 전체 미세조정(TR-1A의 ft-full) | 학습 메모리 32GB(ckpt, 1K) \~ 53GB(2K\~8K) | 40GB급 이상(ckpt 필수), 여유 있게는 48GB급. 80GB급이면 ckpt 없이 4K까지 | docs/15 §6.5의 T24 항목(P50 USD 34) |
| 1.7B 모듈 학습(retrofit) 8K | 1차 29GB, 2차 39~52GB | 48GB급 1장(2차 + k=4는 80GB급) | docs/15 §6.5 T09 |
| 360M 모듈 학습 2차 + 8K + k=4 | 18.3GB | 24GB급 | docs/15 §6.5(135M·1.7B만 있고 360M 항목 없음) |
| 4B급 이상 기반, 시간캡슐 7.24B급 | 학습 메모리 62~135GB | 80~141GB급 | docs/15 §6.6, §6.8, D-75 |
| 8B급 층 (i) readout(P0) | 호출 수가 많고 host는 GGUF로 12시간(근거 없는 어림) | 48GB급 1장(bf16 16.4GB + KV) | docs/15 §6.4 |
| 노트북 점유가 시간 한도를 넘을 때 | 예: 135M 5억 token × seed 5 = 약 250시간(기준 속도) | 노트북과 같은 135M 학습이므로 24GB급이면 충분(속도 이득은 근거 없는 어림) | docs/15 §6.5 T09 |
| 1.7B 층 (ii)의 대량 readout | host 172~446시간 | 노트북 GPU로 대체 가능(§E4-4); 안 되면 24GB급 | docs/15 §6.4 |
| 완전 처음부터 학습(TR-1A (b), D-52) | 계산 규모가 다름 | 별도 추정 없음(docs/15 OPEN-27) | 없음 |

기본 계획에서 클라우드 없이 되는 것: 135M·360M 기반의 모든 학습(전체 미세조정 포함, ckpt·마이크로 배치 사용)과 평가, 1.7B의 LoRA(ckpt) 학습과 모든 추론. 1.7B 기반이 P1 기반으로 선택되면(D-55 (c)) 클라우드가 필수다.

## E10. 실험 기록 체계 (외부 서비스 없이 저장소 안; 제안)

### E10-1. 구조

```
experiments/<phase>/runs/<run_id>/
  manifest.json   # 실행 시작 전에 쓰고 봉인(sha256을 ledger에 기록). §E5-5의 필드
  events.jsonl    # append-only 이벤트(시작, step 요약, checkpoint, 재개, 오염 표시, 종료)
  metrics.jsonl   # 학습 곡선, 호출별 시간·token 수
  outputs/        # 원시 출력(질문별 prompt hash, 출력 token id, 문자열, 상위 log-prob). 큰 것은 보조 HDD로 두고 이 폴더에는 hash와 경로 규칙만
  result.json     # 채점기의 출력(원시 출력만 읽어 생성)
  DONE            # 종료 상태와 출력 hash 목록
experiments/<phase>/ledger.tsv   # run마다 한 줄: run_id, 날짜, 의도 id, manifest sha256, result sha256, 상태, 이전 줄의 sha256(hash chain)
experiments/<phase>/results/*.tsv   # ledger와 result.json에서 스크립트가 만든 표. 손으로 고치지 않는다
experiments/<phase>/seals/<id>.json # 판정 기준 봉인(가설, 임계값, 선택 규칙) — 평가 전 sha256을 ledger에 기록
```

규칙: (1) 결과표의 모든 숫자는 run_id를 가리킨다. (2) ledger는 줄 추가만(수정 금지), 줄마다 앞 줄 hash를 넣어 변조를 감지한다. (3) INVALID·FAILED run도 지우지 않고 ledger에 남긴다. (4) 사람이 만든 요약(문서)은 results/\*.tsv의 hash를 인용한다. (5) git이 시간·작성자를 증명하지만 hash chain은 git 밖에서 쓴 큰 파일의 무결성을 위한 것이다.

### E10-2. docs/07 §5 bundle manifest와의 관계

| 구분 | 겹치는 것 | 다른 것 |
|---|---|---|
| 겹침 | base_model_revision, tokenizer_revision, content_hashes, serialization_format, update_counters, replay_recipe(데이터·절차 재현 정보), source_root_ids(입력 출처) | |
| docs/07의 것 | | schema artifact(상태)의 manifest: layer_bindings, parameter_shapes, slow/fast weights, optimizer_moments, applicability, confidence_calibration, retention_policy, deletion_dependencies, migration_status 등 — 「저장된 상태가 무엇이고 어떻게 다시 읽는가」를 말한다 |
| run manifest만의 것 | | 실행의 환경·의도·seed·장치·예산·결과 hash(「어떻게 만들어졌는가」) |

관계(제안): run manifest가 만든 산출물 중 상태(schema bundle)에 해당하는 것은 docs/07 bundle manifest를 참조한다(run manifest의 outputs에 bundle artifact_id와 content_hashes). 두 manifest를 한 파일로 합치지 않는다. 겹치는 필드(base_model_revision 등)는 같은 이름·같은 값을 쓴다.

## 새 참고문헌

| 번호 | 제목 | 저자·날짜 | URL | 코드 URL | 확인 수준 | 한 줄 요약 |
|---|---|---|---|---|---|---|
| A90 | Reducing Activation Recomputation in Large Transformer Models | Korthikanti 외(NVIDIA), 2022-05-10 | https://arxiv.org/abs/2205.05198 | https://github.com/NVIDIA/Megatron-LM | 본문 일부(§1, §4.1 Eq.(1), §5, Table 2) | 층당 activation = sbh(34 + 5as/h) byte, full recomputation은 2sbh, 시간 overhead 30~40% |
| S218 | Computationally Budgeted Continual Learning: What Does Matter? | Prabhu 외, CVPR 2023 | https://arxiv.org/abs/2303.11165 | https://github.com/drimpossible/BudgetCL | 본문 일부(§2.2, §4, 부록 C) | 예산을 iteration으로 정의하고 전방 = 후방/2로 환산해 방법 사이 예산을 맞춘다 |
| S219 | Fine-Tuning Pretrained Language Models: Weight Initializations, Data Orders, and Early Stopping | Dodge 외, 2020-02-15 | https://arxiv.org/abs/2002.06305 | 명시 없음(실험 data 공개라고 서술) | 본문 일부(§2~§5) | seed(WI·DO)만 바꿔도 크게 변하고 둘의 기여가 비슷하며, 자주 평가하고 일찍 멈추는 방법을 제안 |
| A47 | LoRA Learns Less and Forgets Less | Biderman 외, TMLR 2024 | https://arxiv.org/abs/2405.09673 | https://github.com/danbider/lora-tradeoffs | 본문 일부(§3~§4, 부록 A·C·D) | 학습량 곡선으로 비교, learning rate sweep 필수, 망각은 HellaSwag·ARC-C·Winogrande 평균 |
| A89 | SmolLM2: When Smol Goes Big | Allal 외(Hugging Face), 2025-02-04 | https://arxiv.org/abs/2502.02737 | https://github.com/huggingface/smollm | 본문 일부(§4.1, §4.6, §5, 부록 A·E·G) | 1.7B 중심 서술; 컨텍스트 2k→8k 확장 절차, NIAH·HELMET, 함수 호출 data(APIGen 80k) |
| A91 | PyTorch Reproducibility notes | PyTorch 문서 2.9 | https://docs.pytorch.org/docs/2.9/notes/randomness.html | 해당 없음 | 공개 페이지 | 결정성 설정과 CPU↔GPU·release 사이 재현 보장 없음 |
| A92 | Granite-4.0-350M(+Base) 모델 카드 | IBM, 2025-10-28 | https://huggingface.co/ibm-granite/granite-4.0-350m | https://github.com/ibm-granite/granite-4.0-nano-language-models | 공개 페이지(카드·config) | 28층 전부 attention, 32K, 한국어 포함 12개 언어, 도구 호출 카드 |
| A93 | Qwen3.5-0.8B(+Base) 모델 카드 | Qwen, 2026-03-02 | https://huggingface.co/Qwen/Qwen3.5-0.8B | 명시 없음 | 공개 페이지(카드·config) | Gated DeltaNet 3 : attention 1 하이브리드, 262K, 비전 포함 → retrofit 부적합 |
| A94 | LFM2-350M 모델 카드 | Liquid AI, HF 최종 수정 2026-08-05 | https://huggingface.co/LiquidAI/LFM2-350M | 명시 없음 | 공개 페이지(카드·config) | conv + attention 하이브리드, LFM Open License v1.0 |
| A95 | OLMo-2-0425-1B 모델 카드 | AI2, 2025-05 | https://huggingface.co/allenai/OLMo-2-0425-1B | 명시 없음 | 공개 페이지(카드·config) | 1.48B, 4K context, Apache-2.0, 데이터·중간 체크포인트 공개 |
| A96 | SmolLM2·Qwen3 모델 카드와 config (10개 저장소) | HuggingFaceTB·Qwen | 위 §E1-4의 URL | 해당 없음 | 공개 페이지 | 구조·revision·라이선스·카드 수치 |
| S220 | Benchmarking llama.cpp on legacy hardware | M. Gröber(블로그) | https://www.mgroeber.de/benchmarking-llamacpp-on-legacy-hardware-2.html | 해당 없음 | 2차 출처 | Ryzen AI 7 350 CPU에서 7B Q4_0 pp512 36 / tg128 10 t/s, 스레드 수 증가에 decode 무변화 |
| S221 | geerlingguy/ai-benchmarks | J. Geerling | https://github.com/geerlingguy/ai-benchmarks | 같음 | 2차 출처 | Llama3.2 3B CPU 생성 속도 표(Ryzen AI 5 340 = 23.81 token/s) |
| A97 | WSL2 idle 종료·keepalive 관련 이슈 모음 | Microsoft WSL 이슈·Q&A | https://github.com/microsoft/WSL/discussions/8659 | 해당 없음 | 2차 출처(검색 요약) | vmIdleTimeout만으로는 신뢰하기 어렵고 장기 프로세스·keepalive가 필요하다는 보고 |

저장소 catalog의 기존 항목: A04 Titan-Llama(본문 일부 읽음), A06·A08·A09는 이번에 읽지 않았다.

## 확인하지 못한 것

1. host 메모리 종류·속도·실제 대역폭(DDR5-5600 가정은 근거 없는 어림). llama.cpp·torch의 host 실측 없음(설치하지 않음) → §E4의 모든 속도는 환산이다.
2. 노트북의 RAM, TGP, 절전 설정, WSL 버전·.wslconfig, 디스크 여유, 실제 사용 가능 VRAM, bf16 학습·SDPA flash backend의 sm_120 지원. (접속하지 않음)
3. 모델의 chat template 원문과 tokenizer 세부(tokenizer 파일을 받지 않음). Qwen3의 QK-norm 구현은 모델 코드 미열람.
4. Gemma-3-270m, MobileLLM-R1의 config·카드(gated, 읽기 401). LFM Open License v1.0 전문. Qwen3 기술 보고서의 평가 수치.
5. SmolLM2-135M·360M의 context 확장 절차(논문은 1.7B 서술). 135M·360M의 도구 호출 형식 준수율(카드는 지원하지 않는다고만 읽힘).
6. Titan-Llama의 학습 하드웨어와 안쪽 갱신의 미분 방식(읽은 쪽 범위에 명시 없음). 안쪽 1차 근사가 쓰기 경로를 학습시키는지.
7. PyTorch CPU의 스레드 수에 따른 결정성(문서에 언급 없음), llama.cpp의 결정성(공식 확인 안 함).
8. Prabhu 2023의 seed 수(읽은 범위에 명시 없음). Biderman 2024의 seed 반복(읽은 범위에서 방법당 1 모델로 보임; 확정 아님).
9. 노트북 AI TOPS(992)의 정밀도 기준과 BF16 dense TFLOPS 환산.

## 결정이 필요한 것

1. P1-T04 spike 대상 모델 묶음: SmolLM2-135M·360M + (Qwen3-0.6B, Granite-4.0-350M 병행 여부). 병행하면 어댑터 비용을 spike에서 같이 확인한다.
2. 시간(e2e)의 지위: 「주 지표 = 호출·token·FLOPs, 시간은 같은 장치의 통제 값을 함께 보고」(내 권고)로 확정할지. D-53과 같이 정한다.
3. 예산 맞춤 기준: 계산량(전방 등가 FLOPs) + trainable 파라미터 수 두 축(내 권고)으로 할지.
4. P0 층 (ii) 1.7B의 대량 readout을 노트북 GPU로 옮길지(runcrate 비용 절감, 노트북 점유 증가). host gate는 부분집합.
5. 노트북 접속·장시간 점유 허가와 운영 조건(전원·절전 설정은 사용자만 바꿀 수 있음), 한 번에 점유할 최대 시간.
6. host 환경 구축 허가: uv 기반 Python 3.12 + torch 2.9.1+cpu + llama.cpp 빌드 설치(이번에는 하지 않음).
7. constrained decoding을 모든 arm에 같이 허용할지(135M 형식 병목의 대응).
8. served W를 모델 카드 한도(32K) 대신 8,192로 고정할지(Granite·Qwen3 선택 시 host 시간 4배 방지).

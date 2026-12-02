# 참고문헌·공식 구현 전체 목록

원천 데이터: [catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv). `N`=기억/인지, `R`=리듬/가소성, `S`=SBL·표상·평가, `A`=아키텍처, `E`=자동 연구/진화. 논문과 관련 공식 코드 URL을 한 record에 연결한다. TSV는 GitHub에서 표로 열거나 프로그램으로 읽을 수 있다.

## 확인 수준

- `fulltext-read`: 원문 본문·Methods·부록을 읽고 주장과 수치를 위치와 함께 대조했다. 읽은 판본(VoR/accepted manuscript/preprint)과 해시는 [evidence.json](/home/jimmy/repos/full-continual-learning/research/2026-11-11-sbl-fulltext/evidence.json)에 있다. 코드 실행이나 결과 재현은 아니다.
- `metadata-checked`: 이번 이관에서 공식 arXiv/학회/저널 metadata를 확인했다. 전체 본문 수치의 독립 재검증은 아니다.
- `official-search-checked`: 공식 원문 검색 결과에서 제목/식별자 확인.
- `discussion-import`: 이전 대화/PDF의 참고문헌과 보고를 보존. 이번 작업에서는 재확인하지 않았다.
- `needs-resolution`: 대화에서 언급됐지만 제목/고정 URL의 정확한 대응이 아직 필요하다. 이름·DOI를 만들어 채우지 않는다.

**모든 항목을 읽고 재현했다는 목록이 아니다.** 이 저장소는 자료의 존재/metadata, 원 논문 주장, Melete로의 설계 추론, 실제 재현을 분리한다. 날짜도 최초 공개/개정/게재를 나누며 과거 답변의 최신 상태를 현재 최신이라고 자동 확정하지 않는다.

## 핵심 읽기 경로

### 이론

- N11 [Complementary Learning Systems](https://pubmed.ncbi.nlm.nih.gov/7624455/)
- N12 [Schemas and Memory Consolidation](https://pubmed.ncbi.nlm.nih.gov/17412951/)
- N23 [Schema 정의 검토](https://pubmed.ncbi.nlm.nih.gov/24280650/)
- N07 [Latent-cause memory modification](https://elifesciences.org/articles/23763)
- N03 [기억 전환 회로](https://doi.org/10.1038/s41593-026-02280-6)
- N21/S01 [Tolman–Eichenbaum Machine](https://pmc.ncbi.nlm.nih.gov/articles/PMC7707106/)

### Continuous schema

- S03 [Goudar: population subspace](https://doi.org/10.1038/s41593-023-01293-9)
- S05 [Sequence attractor schema](https://proceedings.nips.cc/paper_files/paper/2025/hash/0a88e621aacf222d3a91d8065c40e4d9-Abstract-Conference.html)
- S06 [Sleep의 dimensionality reduction](https://doi.org/10.64898/2026.05.27.728344)
- S07 [Hippocampo-neocortical compressive RAG](https://doi.org/10.1038/s41467-026-74357-6)
- S23 [Low-rank recurrent schema](https://www.biorxiv.org/content/10.64898/2026.04.10.717706v1.full)
- S24 [Task Schema and Binding](https://arxiv.org/abs/2512.17325)

### 신경망 SBL 구현 원문 검토 (2026-11-11)

11편을 원문으로 읽고 외부 요약을 검증했다. 종합은 [2026-11-11-sbl-fulltext-review.md](/home/jimmy/repos/full-continual-learning/research/2026-11-11-sbl-fulltext-review.md)에 있다.

- 생성 모델 공고화: S31 [Spens & Burgess 2024](https://doi.org/10.1038/s41562-023-01799-z)
- schema 의존 부호화와 neuromodulation: S32 [Hwu & Krichmar 2020](https://doi.org/10.1007/s00422-019-00808-7)
- 동역학·부분공간 schema: S05 Chu 2025, S03 Goudar 2023
- 가소성 수준: S25 Elder 2026, S33 [Miconi & Kay 2025](https://doi.org/10.1038/s41593-024-01852-8)
- 구조/내용 분리와 빠른 binding: S01 TEM 2020, S08 Kumar 2026, S14 Swaminathan 2023(이산 잠재 구조)
- 리뷰·관점: S34 [Structural knowledge 2025](https://doi.org/10.1007/s10462-025-11270-2), S17 The schema spectrum 2026
- 갭 탐색의 가장 가까운 후보: S35 [Separating the what and how](https://arxiv.org/abs/2510.20709)

### 통합 모델의 재료

- A01 [Titans](https://arxiv.org/abs/2501.00663)
- A02 [Nested Learning / HOPE](https://arxiv.org/abs/2512.24695)
- A03 [Language Models Need Sleep](https://arxiv.org/abs/2606.03979)
- A04 [Titan-Llama](https://arxiv.org/abs/2610.19210), [저자 fork](https://github.com/sarahpannn/titans-pytorch)
- A06 [Looped Transformers](https://arxiv.org/abs/2502.17416), A07 [Recurrent Depth](https://arxiv.org/abs/2502.05171)
- A08 [MoD](https://arxiv.org/abs/2404.02258), A09 [MoR](https://arxiv.org/abs/2507.10524)
- A10 [Depth-Attention](https://aclanthology.org/2026.emnlp-main.2085/), A11 [AttnRes](https://arxiv.org/abs/2603.15031), A12 [MoDA](https://arxiv.org/abs/2603.15619)
- A13 [Retrofitted Recurrence](https://arxiv.org/abs/2511.07384), A14 [ETD](https://arxiv.org/abs/2510.07358), A15 [Relaxed Recursive Transformers](https://arxiv.org/abs/2410.20672)

## 분류 규칙

`neural-continuous`, `symbolic`, `discrete-latent`, `hybrid`, `neuroscience`, `adjacent-mechanism`, `evaluation`, `evolution`을 구별한다. 표현과 지속학습은 별도다. Neural activation patching은 세션 간 학습을 자동 의미하지 않고, 확률적 graph는 continuous neural schema와 같지 않다.

S-HAI의 다중 grounding을 다중 schema 생성으로, Spens의 narrative Mistral+xRAG+LoRA와 별도 GPT-2 실험을 한 모델의 통합 성과로 바꾸지 않는다. CLS episodic adapter를 곧바로 추상 schema로 부르지 않는다.

## 2026-11-17 델타 검토에서 추가한 후보

[catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv) 끝의 33행(S36–S46·A19–A38·E05·N32)은 2026-11-17 델타 설계 반영 감사가 추가한 후보다. 11-16~17 Sleep-time 선별 논문, 11-14·11-16 보충 참고문헌 파일에는 있었으나 catalog에 없던 논문, 사용자 공유 링크 카드에서 확정한 논문이다. 확인 수준은 각 행의 status를 따르며 전문 정독(fulltext-read)이 아니다. 사용자 공유 링크에서 확정한 5건은 읽은 범위와 함께 [shared-links-2026-11-17.md](/home/jimmy/repos/full-continual-learning/references/shared-links-2026-11-17.md)에 있다. 영향 가설 기록의 링크 전용 7건(가소성 손실·Hopfield·Attention·MoE·CoT·OpenAI 글·Levels of AGI)은 이번에 넣지 않았다(결정 대기).

## 2026-11-22 A/B/C 비교 실험 보완

[abc-evaluation-2026-11-22.md](/home/jimmy/repos/full-continual-learning/references/abc-evaluation-2026-11-22.md)는 Sleep의 Transformer 적용·비용 비교, TEM의 구조 전이 평가, DiscoverPhysics의 trajectory 기반 법칙 검증, LLM-SRBench의 암기 통제를 연결한다. 각 출처의 실제 확인 범위를 명시하며 전체 재현을 뜻하지 않는다. 새 catalog 항목 S161은 DiscoverPhysics다. 기존 후보 메타데이터와 역사적 ET 모델의 감사 상태를 이번 읽기로 소급 변경하지 않는다.

## 재생성

`python tools/export_references.py`는 TSV에서 JSON/BibTeX를 생성한다. TSV의 일부 제목은 PDF의 설명형 표제이며 `note`에서 이를 명시한다. 저자·DOI·venue를 확실히 모르면 가짜 metadata를 넣지 않는다. 생성 BibTeX는 문헌관리 초안으로, 출판 제출 전 공식 citation과 대조해야 한다.

## 2026-11-23 주간 보고의 선별 원문 대조

신규 참고문헌 S162–S165·A72–A75·E15–E16의 원문 링크·최초 공개/개정/학술지 발행일·읽은 범위와 FCL에 직접 관련된 이유는 [2026-11-23-sbl-sleep-sources.md](/home/jimmy/repos/full-continual-learning/references/2026-11-23-sbl-sleep-sources.md)에 있다. `metadata-checked`는 초록·선택 본문을 확인했다는 뜻이지 원문 정독 또는 효용 재현이 아니다.

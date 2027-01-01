# 18. P0(시험대) 상세 계획: 같은 기반의 소형 모델과 구독 agent 제품으로 추론 시점 시험(TR-1B)의 시험대와 Transformer 방식 대조군을 만든다

**상태 라벨:** 이 문서 전체는 **PROPOSAL**이고 모든 실험은 **NOT RUN**이다(예외는 2026-12-30의 상태 주석에 있다). 수치는 모두 **ESTIMATE**이며 근거 없는 어림은 그렇게 밝혔다. 사용자가 승인한 값이 아니다. 사용자가 한 말(**USER**)은 §1.1에 원문 그대로 따로 적었다. 이 개정의 설계 결정(MD-1203-1 ~ 10)은 사용자가 정한 것이 아니라 설계 제안이다(§1.5). 아직 정해지지 않은 결정의 추천안에 기대는 문장에는 「가정(D-nn 추천안)」을 붙였다. 결정 번호는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10의 번호다. 이 개정에서 실제로 한 것은 구독 agent 제품의 형식 확인 호출 2회(Claude Code 1회, Codex CLI 1회, 추가 금전 비용 없음)뿐이다. 구현, 학습, GPU 실행, 비용 지출은 0회다. 2026-12-03 개정(이전 판 2026-12-02, 2026-11-18).

**인프라 변경 주석 (2026-12-23).** **USER (2026-12-08):** 「runcrate, oci, blaze를 적극 활용. 노트북 사용 금지」. 이에 따라 실제 가중치를 쓰는 실행은 runcrate와 OCI를 쓴다. 노트북은 쓰지 않는다. host에서는 실제 가중치를 돌리지 않는다. 장치를 정하는 서술은 §6.1, §6.2, §6.4의 실행 위치 1·2·4, §6.7, §13.2의 KS-01·KS-13, §13.5, §14.5에서 고쳤다. §8의 계산량과 시간의 표, §9의 작업표, 결정 기록 표, 실행 행렬 TSV의 숫자와 장치 열은 지난 어림이라 고치지 않았다. 고치지 않은 표와 서술의 「노트북」은 옛 어림의 장치 이름이며 지금은 쓰지 않는 장치로 읽는다. 새 처리량과 시간은 내지 않았다.

**상태 주석 (2026-12-30).** 실제 가중치로 돌린 것은 셋이다. (1) 시험대 MVP(P0-1)의 종료 gate: SmolLM2-135M-Instruct로 클라우드의 CPU 인스턴스에서 한 번 돌아 **PASS**다(§9.3). 통과는 경로와 기록이 이어진다는 뜻이고 답의 질을 말하지 않는다. (2) CPU 처리량(BS-4, §6.7). (3) 기반 선택 spike의 GPU 실측(BS-1, 2, 3, 5, 6, 7, §6.7). (1)과 (2)의 값은 [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-30-exit-gate/README.md), (3)의 값은 [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-29-base-spike/README.md)에 있다. 그 값으로 기반을 고르지 않았다. §9.3이 정한 P0 전체의 종료 gate는 **NOT RUN**이다((1)은 그 가운데 층 S를 좁은 범위로 돈 것이다). 지금의 코드와 다른 서술은 §2.4, §3.5 ~ §3.8, §6.7, §7.1, §9.3, §12.1, §13.4에서 고쳤다. 층 S의 gate를 host에서 돈다고 적은 채로 둔 곳(§1.5의 MD-1203-9, §7.1의 V0-30, §9의 P0-T39)은 클라우드의 CPU 인스턴스로 읽는다(위의 인프라 변경). P1과 함께 알아야 하는 계약(장부, 채점을 부르는 방법)은 [22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md)의 C3과 C4에 있고, 여기에는 시험대 안쪽의 것만 적는다.

## 무엇을, 왜 바꿨나 (2026-12-03)

**왜.** 사용자가 2026-12-03에 세 가지를 말했다(**USER**, 원문 전체는 §1.1). 첫째, 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」. 둘째, 「근데 P0는 학습도 없는데 무슨 비용이 저렇게 들게됨? 우리 지금 사용중인 여러 agent들(codex, claude, agy)써서 해보면 되는거 아님?」. 셋째, 「P0,P1모두 상세 계획을 준비해야함. data는 어떤걸 쓰고 실험과정은 어떻게 환경 컨트롤, 학습 레시피, 모델구조등등」. 둘째 문장은 물음의 형태다. 이 문서는 그것을 「구독으로 쓰는 agent 제품을 P0에 쓰자는 제안」으로 읽어 기본 계획에 쓴다. 확정 결정으로 적지 않고 결정 후보 D-78로 올린다.

**어제 비용의 출처 (ARCHIVE, 이전 판의 계산).** 2026-12-02판의 P0는 클라우드 비용 중앙값이 약 USD 427이었다. 행렬 전체(P0-R17 ~ R901, 885행)는 호출 약 130만 번, 입력 약 9.4억 token이었다. 그 가운데 8B 공개 모델을 빌린 GPU에서 돌리는 층이 호출의 약 66%, 입력 token의 약 63%였다. 비용은 더 쏠렸다. 항목별 중앙값의 합 약 USD 321 가운데 그 층이 약 USD 299(약 93%)였고 나머지 층은 약 USD 22였다([compute-p0-by-arm.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/compute-p0-by-arm.tsv), [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)에서 다시 센 값). 비용이 큰 이유는 학습이 아니라 추론 호출의 양이었다. 같은 기반의 소형 모델은 host와 노트북에서 돌고 구독 agent 제품은 구독 한도로 돈다. 그래서 그 층을 선택으로 내리면 기본 계획의 클라우드 비용은 0이 된다.

**달라진 것.**

| 구분 | 내용 | 위치 |
|---|---|---|
| 그대로 둔 것 | UJ0 ① ~ ⑦의 단계와 뜻. 정보 D를 시간순으로 넣고 마지막에 과제 Q를 주는 형식. 다섯 값의 정의. arm 이름 `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`, `np0`와 층 S에서의 뜻. V0-18 ~ V0-30의 번호. P0-T22 ~ T39의 번호. 종료 gate 다섯 항목의 틀. P1 접점의 계약. 이월 설계(§11) | §2.1, §4, §5.1, §7.1, §9.1, §10, §11 |
| 다시 쓴 것 | 대조군의 층 구성(8B 층을 층 S와 층 R로 바꿈). 정보 원천(같은 생성기의 합성 세계와 지어낸 세계 문서, 가정(D-56 추천안)). 분량 칸(nested prefix, 규모 S와 규모 L). 채점(선택지 없는 생성과 결정론 매칭, 천장 gate). 모델 표. 실행 행렬(새 TSV, P0-R902부터). 작업 표(P0-T40 ~ T51 추가). 위협과 결정 후보 | §3, §4, §6, §8, §9, §12 |
| 새로 쓴 것 | 환경 통제(층 R 점검표, 층 S 점검표, manifest, run 기록, 반복 잡음). 한도 예산과 일정(token 식, 하루 상한 규칙, 일정안) | §13, §14 |
| 선택으로 내린 것 | 8B 공개 모델을 빌린 GPU에서 돌리는 층(층 O)과 그 행렬(P0-R17 ~ R901). 층 R의 규모 L(제품 한도를 인위로 줄인 큰 분량, D-81). Antigravity(`agy`)의 자동 실행(D-80의 기본안은 사람이 직접 도는 소수 run) | §6.1, §8.7, §12.5 |

**층 이름의 대응.** 2026-12-02판의 「층 (i)」(8B급 강한 frozen LLM)은 이번 판의 선택 층 O다. 2026-12-02판의 「층 (ii)」(P1의 기반과 같은 모델, 135M급과 1.7B급)는 이번 판의 층 S다. 단 1.7B급은 층 S의 본 행렬에서 빠지고 기반 선택 spike의 확인용으로 남는다. 새 층 R(구독 agent 제품)은 이전 판에 없었다. 이 대응은 이 문단과 §8.7에만 둔다.

**이전 판.** 2026-12-02판 전체는 고정 주소 [18-poc-nonparametric.md (4d7e702)](https://github.com/jimmylegendary/full-continual-learning/blob/4d7e702/docs/18-poc-nonparametric.md)에 있다. 2026-11-18판은 [18-poc-nonparametric.md (d8f5ccd)](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/18-poc-nonparametric.md)에 있다. 이 문서에서 「이전 판 §n」은 그 판들의 절 번호이고, 이전 판의 문장을 본문에 겹쳐 남기지 않았다. 바뀐 것은 위 표, 대응표(§4.4, §7.3, §8.5, §8.7, §9.5), 끝의 변경 기록에 있다.

**이름 주의.** 「P0(시험대)」는 phase 이름이다. 2026-11-18판의 「P0(NP)」, 2026-11-03 계획의 P0, 옛 로드맵의 「P0 연구 계약」, `experiments/phase0`의 「Phase-0」(합성 Bayesian 선형 prediction 실험, ARCHIVE), 2026-11-09 추적 우선순위의 「P0–P2」와 다르다. 정리는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §9가 소유한다.

## 한눈에 보기

**정의.** P0(시험대)는 학습이 없는 phase다. 사용자가 `fcl` CLI에서 arm을 골라 정보 D를 시간순으로 넣고 마지막에 과제 Q를 주면, 답이 나오고 다섯 값의 장부가 쌓이며 채점 보고가 나오는 **실제 시스템**이다. 이 시스템으로 사용자의 쉬운 시험 2, 곧 추론 시점 비교 TR-1B([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2)의 시험대와 Transformer 방식 대조군의 기준선 곡선을 만든다. **Melete에 관한 주장은 없다.** HOPE(Sleep) 군과 Melete 군은 P1부터 같은 시험대에 들어온다(§10).

- **층 둘과 선택 하나.** **층 S(같은 기반):** P1이 쓸 소형 공개 가중치 모델(기본 후보 SmolLM2-135M-Instruct와 SmolLM2-360M-Instruct)을 자체 runtime에서 돌린다. 통제된 비교는 이 층에서만 한다. **층 R(참고):** 구독으로 쓰는 Claude Code와 Codex CLI를 자동으로 돌린다. P1의 Melete와 기반이 다르므로 참고선이다. **층 O(선택):** 8B 공개 모델을 빌린 GPU에서 돌리는 이전 판의 층. 기본 계획에서 뺐다.
- **분량.** 규모 S(주): 층 S 모델의 served 한도 W(8,192)에 대한 비율로 in 0.25W, near 0.85W, over2 2W를 같은 세계의 앞부분을 잘라 만든다. 층 R에게는 모든 칸이 제품 한도 안이다. 층 R에서 분량 칸은 비용 곡선을 그리는 데만 쓴다. 규모 L(선택, 사용자 승인 뒤): 층 R의 제품 한도를 인위로 줄인 뒤 그 한도의 0.85배와 2배, 세계 4개(D-81).
- **재료.** 영어로 만든 지어낸 세계. 구조 family F1(역할–결과 규칙표)과 F2(보고선 상속), 낯선 구조 전용 F3. 렌더링 둘(관측 조각, 문서). 과제 네 종류와 되묻기 문항. 선택지 없는 생성과 결정론 매칭으로 채점. 기본 규모는 dev 세계 10, sealed 세계 40(가정(D-56 추천안)).
- **비용과 한도.** 기본 계획의 클라우드 비용은 0이다. 드는 것은 구독의 주간 한도, host와 노트북의 시간, 작업 시간이다. 층 R 전체의 논리 입력 token은 제품당 약 0.62억(Claude Code)과 약 1.35억(Codex CLI)이다(ESTIMATE). 구독 한도 소비율은 제품 spike(P0-T42)에서 잰다. 하루 몫 상한과 중단선을 둔다(§14).
- **일정.** 필수 작업 시간 합 약 464시간(선택 포함 약 504시간, §9.1). 달력 기간은 속도의 가정에 달렸다. 한 줄기가 주 30 작업 시간으로 일하는 가정에서는 세 줄기 병행으로 약 13주(약 10 ~ 18주)이고, agent 세션이 하루 10 ~ 16 작업 시간씩 세 줄기로 돌면 가장 긴 줄기(약 260 작업 시간)가 약 2.5 ~ 4주이고 여기에 run 대기와 승인·구독 한도·노트북 점유의 대기가 더해진다(§9.2, §14.6).
- **결정.** 새로 생긴 D-78(참고 층을 구독 agent 제품으로), D-80(Antigravity의 사용 범위), D-81(규모 L과 구독 한도의 하루 상한), D-82(로컬 장비 준비)와 남은 D-55, D-56, D-63 ~ D-67(§12.5).

| 이 문서가 정하는 것 | 위치 | 규모 |
|---|---|---|
| 지위, 범위, 보이는 것과 보이지 않는 것, 이 개정의 설계 결정 | §1 | MD-1203-1 ~ 10 |
| 사용자 여정 UJ0, 구조, 프로세스 경계, CLI(backend 둘) | §2 | UJ0 7단계 |
| 시험 재료: 세계 모형, 분량 칸, 과제 4종과 되묻기, 채점, 천장 gate, 분할, 누수 점검, 정답 표지, 규모 표, 실제 예 | §3 | D-56 가정 |
| arm 정의(층 S, 층 R), 문항을 묻는 방식, 층 R 실행 방법 | §4 | 층 S 6 + 진단 1, 층 R 5 |
| 재는 값 다섯과 추가 장부, 층별 추출, 고정 token 보정, FLOPs | §5 | |
| 모델과 제품: 층 S 후보, 층 R 고정 규칙, 선택 층 O, 기반 선택 spike | §6 | 후보 5종, 제품 2종 |
| 검증 목록 V0-18 ~ V0-41과 이전 V0의 대응 | §7 | 계약 + 기준선 + Product |
| 실행 행렬과 시간 추정 | §8, [p0-exec-matrix-v2.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/p0-exec-matrix-v2.tsv) | P0-R902 ~ R1461(560행) |
| 작업 표, 종료 gate의 상세, 절삭 순서 | §9 | P0-T22 ~ T51, 약 504시간 |
| P1 접점: 모델 군이 따라야 하는 계약 | §10 | |
| 이월 설계: suite S-B·S-C·S-D, ET-3p run, Sleep-NP | §11 | 이번 판에서 바꾸지 않음 |
| 위협, 한계, D-56, 가정의 표, 새 결정 후보 | §12 | D-63 ~ D-67, D-78, D-80 ~ D-82 |
| 환경 통제 | §13 | 점검표 두 개 |
| 한도 예산과 일정 | §14 | 하루 상한 규칙 6개 |

**다른 문서와의 경계.** phase 정의, 회귀 gate, 결과 등급, 결정 표, `hope-`·`mel-` arm은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 소유한다. 핵심 항목과 TR-1·TR-2의 초안은 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md), ET의 정의는 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md), feature 정의는 [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md), 논문 주장은 [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md), token·GPU-시간·비용은 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 소유한다. 이 문서는 P0의 작업 단위, 실행 행렬, V0를 소유하고 다른 문서의 값을 복제하지 않는다. 읽는 순서는 §2.1(여정), §4(arm), §5(장부), §8(행렬), §9(작업과 gate)다. 조사 기록은 [agent-backends.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/agent-backends.md)(구독 agent 제품의 실행·측정·한도), [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md)(정보 D와 과제 Q의 생성 명세, 평가 규약, 통계), [data-examples.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-examples.md)(그 실제 예시), [base-env-compute.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/base-env-compute.md)(소형 기반 모델, 로컬 환경 통제, 메모리·시간 어림)에 있다. 이 문서는 그 내용을 요약하고 절 번호로 가리킨다.

## 1. 지위와 범위

P0(시험대)는 학습이 없고 Melete에 관한 주장이 없는 시험대와 대조군의 단계다. 통제된 비교는 P1과 같은 소형 모델의 층 S에서만 한다. 구독 agent 제품의 층 R은 날짜와 버전이 붙은 참고선이다. 사용자가 한 말은 §1.1의 원문뿐이고 그 밖의 모든 것(phase 내용, arm 이름, 수치, 이 개정의 뼈대 결정)은 PROPOSAL이다.

### 1.1 USER 원문

**USER (2026-12-03).** 아래는 사용자가 입력한 진술을 글자 그대로 옮긴 것이다. 앞뒤 사정과 읽기는 [2026-12-03-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-03-discussion.md)에 있다.

```text
일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해
근데 P0는 학습도 없는데 무슨 비용이 저렇게 들게됨? 우리 지금 사용중인 여러 agent들(codex, claude, agy)써서 해보면 되는거 아님?
그리고 P0,P1모두 상세 계획을 준비해야함. data는 어떤걸 쓰고 실험과정은 어떻게 환경 컨트롤, 학습 레시피, 모델구조등등. P0는 좀더 쉬울 수 있지만 그거에 맞게 준비하고 P1은 또 더 복잡한 준비가 필요할듯해. 어떤걸 준비할지도 니가 스스로 생각해보고 일단 P0,P1에 대한 상세계획 리서치 및 준비해
```

| 원문의 부분 | 이 문서의 읽기 (PROPOSAL) | 이 문서에서 |
|---|---|---|
| 「일단 P0, P1까지 해서 메커니즘의 증명을 해야할듯해」 | 당면 범위는 P0와 P1이고 그 목표는 메커니즘의 증명이다. 「증명」으로 인정할 판정의 정의는 설계 제안이다 | 이 문서는 P0의 상세 계획이다. P0가 맡는 것은 시험대와 Transformer 방식 대조군이다 |
| 「근데 P0는 학습도 없는데 무슨 비용이 저렇게 들게됨?」 | P0의 비용 추정에 대한 물음이다 | 비용의 출처를 머리에서 밝혔고 기본 계획의 클라우드 비용을 0으로 했다(§14) |
| 「우리 지금 사용중인 여러 agent들(codex, claude, agy)써서 해보면 되는거 아님?」 | 구독으로 쓰는 agent 제품을 P0에 쓰자는 제안이다. 물음의 형태다. 「agy」는 Antigravity CLI로 읽었다. 이 문서는 제품을 참고 층으로 두는 쪽으로 읽었다. 제품을 Transformer 방식 대조군의 주 LLM으로 쓰자는 뜻으로도 읽을 수 있는데, 제품의 모델은 P1의 Melete(소형 공개 모델 기반)와 기반이 달라 통제된 비교가 되지 않으므로 기본안으로 삼지 않고 D-78의 선택지 (d)로 올렸다 | 층 R(Claude Code, Codex CLI)과 D-80(Antigravity). 확정 결정이 아니라 D-78로 올린다. 클라우드 비용이 0이 되는 것은 제품을 쓰기 때문만이 아니라 8B 임대 층을 선택으로 내리고 통제 층을 소형 공개 모델(host와 노트북)로 둔 결과다 |
| 「P0,P1모두 상세 계획을 준비해야함. data는 어떤걸 쓰고 실험과정은 어떻게 환경 컨트롤, 학습 레시피, 모델구조등등」 | 상세 계획이 담을 것은 data, 실험 과정, 환경 통제, 학습 레시피, 모델 구조다 | data는 §3, 실험 과정은 §4 ~ §9, 환경 통제는 §13. 학습이 없는 P0에는 학습 레시피와 모델 구조 절이 없다 |
| 「P0는 좀더 쉬울 수 있지만 그거에 맞게 준비하고 P1은 또 더 복잡한 준비가 필요할듯해」 | P0는 P1보다 쉬울 수 있으나 그에 맞게 준비하라는 뜻이다 | P0 준비의 무게는 재료(§3), 제품 환경 통제(§13), 한도 관리(§14)에 있다 |
| 「어떤걸 준비할지도 니가 스스로 생각해보고 일단 P0,P1에 대한 상세계획 리서치 및 준비해」 | 준비 항목의 선정을 맡기고 조사와 준비를 요청했다 | 이 문서의 절 구성과 조사 기록 넷 |

**한계.** 이 원문은 2026-12-02에 결정 대기로 올린 항목(기반 모델의 크기 D-55, 「정해진 분량의 정보」의 선택 D-56, P1의 범위 D-77, 가정 다섯)에 답하지 않았다. 이 문서는 그 추천안을 계속 가정으로 둔다(§12.4). 「메커니즘의 증명」이 무엇을 통과하면 성립하는지는 P1 상세 계획이 제안한다. 이 문서가 말하는 P0의 판정(V0)은 그 증명의 일부가 아니라 시험대와 대조군의 계약과 기준선이다.

**USER (2026-12-02, 쉬운 시험 2).** 아래는 핵심 재진술 가운데 추론 시점 시험의 줄을 글자 그대로 옮긴 것이다. 전문은 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 「사용자 원문: Melete의 핵심」 블록에 있다.

```text
      2. inference time에 transformer는 주어진 정보를 a. 그대로 다 쓰기, b. compaction으로 쓰기, c. agent를 활용해 file, rag등으로 효율적으로 나눠서 쓰기로 분화해서 테스트하고 이때 몇번의 llm 호출, 매 호출 시 context length와 e2e time, total used token과 과제달성 정도를 측정하고 melete의 경우 주어진 정보를 시간축으로 그냥 계속 넣고 마지막 과제 정보를 요청시 과제달성 정도와 e2e time을 비교해서 측정함
    - 위와 같이 측정하는게 model 학습 자체의 한계를 확장가능한지 테스트 하는것이고 이게 더 쉽고 직관적인 테스트로 보임. 이거 이후에 inductive bias를 평가 가능한 einstein test나 그와 유사한 다른 테스트를 찾거나 만들어서 테스트하는 2 track이 필요함
```

**USER (2026-12-02, 결정).** assistant가 다섯 가지를 물었고 사용자는 「1,2,3 추천대로 동의」라고 답했다. 둘째 질문(D-49)의 추천은 「추론 시점 비교의 시험대와 Transformer 방식 대조군(다 쓰기, compaction, agent)을 완성하는 단계로 다시 정의」였다. 질문과 답의 표는 같은 기록의 「사용자 원문: 결정」 블록에 있다.

**USER (2026-11-18).** 무학습 단계의 출발이 된 요청의 줄이다. 전문과 경계는 [2026-11-18-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-11-18-discussion.md)에 있다.

```text
그리고 이걸 달성하기 위한 POC로 검증은 어떤것들 진행할지(모델 학습없이 non parameter 기반의 무언가로 POC검증을 먼저 해보자), 그뒤 단계별 구현(근데 모든 단계는 각 단계가 완전하게 종료되어 독립적으로도 의미를 가지고 돌릴 수 있는 상태여야함)계획과 각 단계별(최초 poc포함)논문을 쓴다면 어떤 주장을 할것이고 논문 제목, 초록을 어떻게 할지 그것도 써서 준비해둬
```

**PROPOSAL (읽는 방식).** 2026-12-02 원문의 a, b, c를 이 문서는 아래처럼 읽는다. 사용자가 정한 것은 D-49의 방향이고 세부 읽기는 작성자의 제안이다.

| 원문의 말 | 이 문서의 읽기 |
|---|---|
| a. 그대로 다 쓰기 | `ctx-full`. D 전체와 과제를 context에 넣는다. 한도를 넘으면 「불가」로 기록한다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2). 층 R에서는 제품의 창이 D보다 크므로 「불가」가 생기지 않는다(규모 L 제외) |
| b. compaction으로 쓰기 | `ctx-compact`. D를 순서대로 읽으며 요약을 갱신하고 마지막에 요약과 과제를 준다. 두 층 모두 harness가 조각 묶음을 순서대로 주는 방식이 주 방식이고, 제품의 자동 compaction은 spike에서 발동 여부를 본다 |
| c. agent를 활용해 file, rag등으로 효율적으로 나눠서 쓰기 | `agent`(도구 loop), 그 부분인 `rag`(agent 없는 검색), 층 S에서는 가장 강한 형태로 `np0`(비모수 schema 기억). `np0`를 이 계열에 넣는 것은 D-49 (a) 선택지의 문구([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8)에 있던 것이고 사용자에게 물은 문구에는 없었다(PROPOSAL). 층 R의 `agent`는 제품의 agent 모드다 |
| 몇번의 llm 호출, 매 호출 시 context length와 e2e time, total used token과 과제달성 정도 | §5.1의 다섯 값 |
| melete의 경우 주어진 정보를 시간축으로 그냥 계속 넣고 마지막 과제 정보를 요청 | 모든 arm이 같은 형식을 따른다. 정보 D를 시간순으로 넣고 마지막에 과제 Q를 준다. Melete 군은 P1부터 같은 형식으로 들어온다(§10) |
| model 학습 자체의 한계를 확장가능한지 | TR-1(학습 한계의 확장). P0는 그중 추론 시점 비교 TR-1B의 시험대와 Transformer 쪽 기준선이다 |
| 모델 학습없이 non parameter 기반의 무언가로 | P0에는 가중치 갱신이 없다. 비모수 schema 기억은 `np0` arm으로 남되 제품의 대역이 아니라 대조군이다(MD-1202-I) |
| 모든 단계는 … 독립적으로도 의미를 가지고 돌릴 수 있는 상태 | P0도 실제 인터페이스와 실제 의존성으로 끝까지 도는 전체 제품으로 끝난다(§1.4) |

### 1.2 지위와 근거 표기

이 문서 전체는 **PROPOSAL**이고 모든 실험은 **NOT RUN**이다(예외는 2026-12-30의 상태 주석에 있다). 수치는 **ESTIMATE**이고 식을 붙였다. 식 없이 둔 어림은 「근거 없는 어림」이라고 적었고 실측 대상이다. 문헌과 제품 문서는 **LITERATURE**로 표시하고 확인 수준(공개 페이지, 본문 일부, 코드 열람 등)과 조사 기록의 위치를 적는다. 과거 Melete 기록은 **ARCHIVE**이며 이 저장소에서 새로 실행하지 않았다. 미결정은 **OPEN**과 결정 번호로 표시한다. 사용자가 정하지 않은 D-48 (a), D-51 (i), D-52 (a), D-53 (a), D-55 (a), D-56, D-57의 추천안을 가정으로 두고 쓰며, 그 가정에 기대는 주요 자리에 「가정(D-nn 추천안)」을 붙였다(모든 문장에 붙인 것은 아니다). 가정이 바뀌면 달라지는 곳은 §12.4의 표에 모았다. 이 개정에서 실제로 한 일은 형식 확인 호출 2회뿐이다. 그 밖의 제품 동작은 문서 근거이거나 미확인이며 제품 spike(P0-T42)에서 확인한다. 결과 숫자, 임계값, 최소 효과, seed 수는 쓰지 않는다. 판정 규칙은 형식과 확정 시점만 쓰고 값은 [자리표시자]로 둔다.

### 1.3 이 단계가 보이는 것과 보이지 않는 것

| 주장 | P0(시험대)에서 | 이유와 상한 |
|---|---|---|
| TR-1B의 시험대(정보 투입, 과제, 채점, 장부, 저장·복원, 수정·삭제)가 실제 CLI에서 층 S의 모든 arm에 같은 경로로 돈다 | 보인다(Contract, Product) | V0-18 ~ V0-24, V0-30. 등급 1 |
| 분량이 늘 때 어느 Transformer 방식이 언제 무너지는가, 방식마다 비용 구조가 어떻게 다른가, 과제 종류별로 어떻게 다른가 | 보인다(층 S의 기준선) | V0-25 ~ V0-27. 이 정보 원천, 이 소형 모델, 이 분량 단계의 범위에서 등급 2. 조건을 채운 주장은 3 시도 |
| 비모수 schema 기억(`np0`)이 같은 frozen LLM·같은 예산 상한의 `agent`, `rag`, `ctx-compact`보다 나은가 | 보인다(층 S의 대조군 사이 비교) | V0-28. 결과가 어느 쪽이든 Melete의 주장이 아니다 |
| P1의 기반 후보에서 어느 방식이 성립하고 어느 칸이 달라지는가 | 보인다 | V0-29. 기반 선택 spike(P0-T25)의 결과가 D-55의 자료가 된다 |
| 구독 agent 제품(Claude Code, Codex CLI)이 같은 D와 Q에서 낸 값, 그리고 호출·token·시간의 규모 | **참고선으로만** 보인다 | V0-31, V0-32, V0-37 ~ V0-41. 제품·버전·모델·날짜가 붙은 값이다. 모델 크기·학습·내장 지시가 다르므로 통제된 비교가 아니다 |
| Melete나 HOPE(Sleep)가 Transformer 방식이나 제품보다 낫다 | **보이지 않는다** | P0에는 두 군이 없다. 제품과의 비교는 통제된 비교가 아니다(MD-1203-10) |
| schema가 형성됐다, 가중치 수준의 간섭 해소, 내부 depth 효율 | **보이지 않는다** | 가중치가 바뀌지 않는다. 「형성」은 경로의 이름으로만 쓴다(MD-1202-F) |
| 배포 전 학습 비교(TR-1A) | **보이지 않는다** | 학습이 없다. P1부터. 가정(D-52 추천안) |
| inductive bias 시험(TR-2, ET 사다리) | **보이지 않는다** | P0에는 ET가 없다. ET-0 도구 준비는 P1 ~ P2부터. 가정(D-48 추천안). 이전 판의 ET 설계는 §11 |
| 자연어 일반, 다른 모델 계열, 실제 consumer | **보이지 않는다** | 정보 원천이 합성이고 모델이 제한된다. 확대는 P5 |

### 1.4 무학습 대조군이고, 그래도 완결 제품이다

P0(시험대)의 시스템은 외부 frozen LLM을 쓴다. 헌장 U05와 [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) §3, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §1.3이 말하는 대로 이 구성은 사용자의 최종 목표인 통합 모델이 아니며 대조군이다. 뒤 phase는 P0의 모듈을 학습 모듈로 바꾸는 것이 아니라, 같은 시험대 위에 HOPE(Sleep) 군과 Melete 군을 더해 같은 대조군과 비교한다(MD-1202-I).

동시에 P0는 **mock이나 조사 단계가 아니다**(MD-1202-E). 종료 때 사용자는 host 터미널에서 실제 `fcl` CLI로 arm을 고르고, 실제 frozen 공개 가중치 LLM에 실제 정보를 시간순으로 넣고, 마지막 과제를 주고, 장부와 채점 보고를 받는다. 층 R은 실제 제품 CLI가 실제 구독 로그인으로 실제 모델을 호출한다. `agent`는 실제 파일을 쓰고 읽으며, `np0`는 실제 schema record를 쓰고, runtime은 실제로 종료·재기동된다. mock과 fake는 진단용이며 종료 gate의 증거가 아니다. 한도 보호 장치의 주입 시험은 사용률을 읽는 부분만 시험용 값으로 바꾸고 나머지는 실제로 돈다(V0-33).

「P1은 MVP」라는 사용자 전역 규칙과의 관계는 이렇게 읽는다. P0(시험대)는 학습이 없는 시험대·대조군 단계이고 Melete의 MVP는 P1이다(MD-1202-E). D-15(무학습 단계를 먼저 두는 구성과 「P1은 MVP」의 관계)를 이렇게 읽는 것은 D-49에서 나온 작성자의 제안(PROPOSAL)이고 사용자 확인 대기다. 그 상태는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유한다.

### 1.5 이 개정의 설계 결정 (MD-1203-1 ~ 10)

아래 열 가지는 이 개정에서 정한 설계 제안이다. **사용자가 정한 것이 아니다.** 사용자가 정한 것은 §1.1의 원문뿐이다. 각 결정은 해당 절에 자세히 있다.

| 번호 | 설계 결정 (PROPOSAL) | 위치 |
|---|---|---|
| MD-1203-1 | 대조군의 층을 다시 나눈다. 층 S(같은 기반, 소형 공개 가중치 모델을 자체 runtime으로), 층 R(참고, 구독 agent 제품), 층 O(선택, 8B 공개 모델을 빌린 GPU). Antigravity는 D-80을 따른다. 기본 계획의 클라우드 비용은 0이다 | §4, §6 |
| MD-1203-2 | 분량의 두 규모. 규모 S(주)는 층 S 모델의 served 한도 W에 대한 비율(in 0.25W, near 0.85W, over2 2W. 규모 「기준」은 over4 4W를 더한다, §3.10)로 같은 세계의 앞부분을 잘라 칸을 만든다. 층 R에게는 모든 칸이 한도 안이다. 규모 L(얇게, 선택, 승인 뒤)은 제품 한도를 인위로 줄여 0.85배와 2배, 세계 4개다 | §3.3, §8, §14 |
| MD-1203-3 | 시험 재료는 조사 기록 data-spec의 명세를 따른다(F1, F2, F3, 렌더링 둘, 과제 네 종류와 되묻기, 생성 모드와 결정론 매칭, 천장 gate, 세계 단위 쌍 비교와 bootstrap, 봉인 seed의 hash 파생). 기본 규모는 「작게」다 | §3 |
| MD-1203-4 | arm. 층 S는 `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`(도구 loop가 될 때만), `np0`, 진단용 `oracle-ctx`. 층 R은 `np0`를 뺀 다섯. 층 S는 문항마다 독립, 층 R은 세션 하나에 문항 12개 안팎을 차례로 묻는다 | §4 |
| MD-1203-5 | 재는 값. 사용자가 든 다섯 값을 층마다 어디서 뽑는지 표로 고정한다. 고정 token은 `base` arm으로 재서 원값과 보정값을 함께 낸다. 시간은 같은 장치에서 통제한 값만 비교하고 호출 수와 token을 주 지표로 둔다 | §5 |
| MD-1203-6 | 환경 통제. 층 R은 설정·메모리·hook·MCP·skill 차단, API 키 제거, 작업 디렉터리 격리, 모델·effort·버전 고정, 한 번에 하나씩 실행. 층 S는 환경 lock, 결정성 설정, seed, revision hash, greedy, manifest. 닫힌 제품의 통제 불가 항목은 날짜와 버전을 붙여 보고하고 반복해 잡음을 잰다 | §13 |
| MD-1203-7 | 구독 한도의 보호. 시작 전 사용률 확인, 하루 몫 상한, 중단선, 한도에 닿으면 멈추고 같은 run을 재개(다른 계정·모델·API 키로 넘어가지 않음), 사용자의 작업 시간대 회피. 숫자는 제안값이고 D-81에서 사용자가 정한다 | §14 |
| MD-1203-8 | spike 둘을 P0의 앞쪽 작업으로 둔다. 기반 선택 spike(P0-T25)와 제품 spike(P0-T42) | §6.7, §8.3 |
| MD-1203-9 | 종료 gate. UJ0 ① ~ ⑦을 실제 CLI와 실제 가중치로 층 S에서 끝까지 돈다(host). 층 R은 작은 묶음(세계 1 × arm 5 × 칸 1 × 제품 2)이 실제 제품으로 끝까지 도는 것을 gate에 넣고 전체 readout은 별도 작업이다. 뒤 phase의 회귀는 층 S만 다시 돈다 | §9.3 |
| MD-1203-10 | 문구의 상한. 층 R의 결과는 날짜와 버전이 붙은 참고선이다. 「Melete가 제품보다 낫다/못하다」를 통제된 비교처럼 쓰지 않는다. 구독으로 무인 실행하는 것의 약관상 위치는 명시적 금지도 허용도 찾지 못했다는 조사 결과를 그대로 적고 D-78에 올린다 | §6.5, §12.5 |

## 2. 제품 정의: UJ0, 구조, 프로세스 경계, CLI

UJ0 ① ~ ⑦은 그대로다. 달라진 것은 backend다. 같은 `fcl` CLI와 같은 session 프로토콜 위에서 `--base`가 로컬 runtime(층 S)이나 제품 CLI(층 R)를 가리킨다. 층 S는 ① ~ ⑦을 모두 돌고 층 R은 ① ~ ⑤를 돈다. 제품 실행은 run마다 새 빈 작업 디렉터리에서 사용자 설정과 격리되어 돈다.

**PROPOSAL.** 이름(`fcl`, 명령어, 옵션, 디렉터리)은 가칭이다. 모델 군은 `--group transformer|hope|melete`, 기반은 `--base <backend>:<id>`, Transformer 군 안의 정보 사용 방식은 `--arm`으로 고른다(MD-1202-B). P0에서 실제로 도는 군은 `transformer` 하나다. `--base`의 형식(가칭)은 두 가지다.

| 형식 | 뜻 | 예 | 기록되는 것 |
|---|---|---|---|
| `local:<모델 id>[@<revision>]` | 층 S. 자체 runtime의 PyTorch backend가 공개 가중치를 greedy로 돌린다. revision을 생략하면 manifest의 고정값을 쓴다. 다르면 거부한다 | `local:HuggingFaceTB/SmolLM2-135M-Instruct` | revision, 가중치 파일 hash, tokenizer hash, served W, 장치 |
| `product:<제품>/<모델 id>[/<effort>]` | 층 R. 제품 CLI를 자식 프로세스로 실행한다. 제품은 `claude`, `codex`, `agy`. 모델 id는 별칭이 아니라 전체 이름이다. effort를 생략하면 manifest의 고정값을 쓴다 | `product:claude/<전체 모델 이름>/medium` | 제품 버전, 요청한 모델과 응답한 모델, effort, 인증 방식, 도구 목록, 구독 한도 사용률의 전후 |

제품의 버전은 flag가 아니라 manifest에 고정한다. 시작과 끝의 버전이 다르면 그 구간을 INVALID로 둔다(§13.1). 2026-11-18판의 `--model <모델 id>`는 `--base local:<모델 id>`로 읽는다.

### 2.1 사용자 여정 UJ0

UJ0은 P0(시험대)의 여정이다. 단계 번호는 ①부터 새로 붙였다. 2026-11-18판의 UJ0(① ~ ⑭)과는 번호의 뜻이 다르다. 뒤 phase는 UJ0을 회귀 gate로 다시 돌리고, P1부터는 HOPE(Sleep) 군과 Melete 군도 §10의 계약을 따라 같은 UJ0을 돈다(회귀 gate의 누적표는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §6이 소유한다). 회귀는 층 S만 다시 돈다. 제품은 날마다 바뀌므로 층 R은 회귀 대상이 아니다(§10).

| 단계 | 사용자가 CLI에서 하는 일 | 실제로 일어나는 일 | 남는 기록 | 관련 V0 |
|---|---|---|---|---|
| ① 세션 시작 | `fcl models check --base <형식>`, 이어서 `fcl session start --group transformer --base <형식> --arm <arm>` | 층 S: 모델 revision과 가중치 hash, backend 능력(생성, 로그우도, 임베딩, 도구 호출 형식), context 한도 W, arm manifest hash, state digest가 표시된다. 층 R: 제품 버전, 인증 방식(구독 로그인), 요청한 모델과 effort, 도구 목록과 격리 상태, 구독 한도 사용률과 오늘 남은 몫이 표시된다. `--group hope`와 `--group melete`는 「P1부터」라는 오류로 거부된다 | 증거 원장 run ID, session manifest | V0-23, V0-32, V0-33 |
| ② 정보 D를 시간순으로 투입 | `fcl experience add`(조각 하나) 또는 `fcl eval`의 투입 단계(묶음) | 조각마다 root ID(내용 hash), 순서, 시각이 source ledger에 남는다. 층 S는 arm별 투입 처리가 실제로 돈다: `ctx-full`은 버퍼에 쌓고, `ctx-compact`는 요약을 갱신하고, `rag`는 색인하고, `agent`는 도구로 파일을 쓰고, `np0`는 schema record를 판정하고 쓴다. 층 R은 `ctx-compact`만 투입 구간에 제품을 호출하고(요약 갱신), `agent`는 조각을 파일로 배치하고, `rag`는 harness가 색인한다 | 투입 구간의 호출·token·시간, 저장 증가 | V0-20, V0-24 |
| ③ 마지막 과제 Q | `fcl task --set <Q 묶음>` 또는 `fcl ask` | 투입이 끝난 뒤에만 과제가 열린다. arm이 자기 state로 답한다. 응답마다 응답 범주(답, 보류, 불가)와 호출 trace가 남는다. 층 R은 세션 하나에서 고정된 문항 부분집합을 차례로 묻는다(§4.5) | 과제 구간의 호출·token·시간, 호출마다의 context 길이 | V0-20 |
| ④ 채점과 보고 | `fcl ledger show`, `fcl report` | evaluator가 별도 프로세스에서 채점한다. 보고서에 다섯 값(§5.1)과 추가 장부, 과제 종류별 점수, 결과 상태와 등급 필드가 필수로 찍히고, 등급에 맞지 않는 문구는 검사기가 막는다. 채점 명령은 판정하지 않는다: 결과 상태는 NOT RUN, 등급은 0으로 찍히고 근거 자격과 리허설 표시가 함께 나온다. 층 R의 표에는 제품·버전·모델·날짜가 붙는다 | 등급 보고서 | V0-19, V0-25 ~ V0-27, V0-41 |
| ⑤ arm과 분량을 바꿔 반복 | `--arm`만 바꿔 같은 D와 같은 Q로 다시 돈다. 배치는 `fcl eval --layer S` 또는 `--layer R`, `--volume in,near,over2` | 모든 arm이 같은 CLI, 같은 session 프로토콜, 같은 evaluator를 쓴다. 층 S는 같은 runtime 경로를 쓰고 층 R은 제품 backend 어댑터를 거친다. 분량 단계별 곡선이 한 보고서에 나란히 놓인다. 층 S와 층 R은 같은 곡선에 올리지 않는다 | arm별 보고서, 분량–품질·분량–비용 곡선 | V0-23, V0-25 ~ V0-29, V0-41 |
| ⑥ 저장, 종료, 재시작, 복원 | `fcl save`, `fcl session stop`(중단), `fcl session resume`(저장본의 복원을 포함한다)이나 `fcl restore`, `fcl experience close`, 같은 Q | **층 S만.** 원자적 commit, runtime 프로세스의 실제 종료·재기동, 모델 revision 불일치 거부, 같은 장치에서 같은 답(결정적 decoding, 장치별 허용오차). 「같은 답」은 다시 물은 답(`outputs/reasks.jsonl`)을 처음 받은 답(`outputs/predictions.jsonl`)과 견준 것이다 | 재시작 전후 프로세스 ID, 응답 동등 검사 | V0-18, V0-21 |
| ⑦ 정보의 수정·삭제 뒤 재평가 | `fcl source retract --root <id>` 또는 `fcl source replace`, `fcl experience close`, 이어서 같은 Q | **층 S만.** 철회한 조각을 빼고 남은 조각을 같은 순서로 다시 투입해 arm의 state(요약, 색인, 파일, schema record)를 재구성한다. 판정은 셋이다: 다시 만든 state의 hash가 그 조각 없이 처음부터 넣은 것과 같다, 철회한 글이 뒤의 prompt에 없다, 남은 조각마다의 hash가 그대로다. 그 조각에 기대던 문항의 답 변화율과 무관한 문항의 유지율은 보고할 값이다 | 삭제 동등 검사, 재평가 보고 | V0-22 |

과제 종류 「나중 정보가 앞 정보를 고친 경우」는 ②의 정보 안에 수정 사건이 들어 있는 경우이고, ⑦은 사용자가 source를 철회하거나 바꾸는 경우다. 둘은 다른 시험이다. 층 R에서 ⑥과 ⑦을 하지 않는 이유는 제품의 대화 state가 저장·복원·재구성의 대상이 아니기 때문이다. 제품 세션의 기록은 원시 출력으로만 남는다.

과제 뒤의 복원·철회·교체는 같은 칸의 투입을 다시 연 것이다. 그래서 다음 과제 앞에 `fcl experience close`를 다시 부른다. `fcl session resume`과 `fcl session stop`은 프로토콜의 restore와 shutdown 위에 지은 명령이다.

### 2.2 구조

```mermaid
flowchart TB
  user["사용자 터미널"]
  cli["fcl CLI"]
  proto["session 프로토콜 stdio JSON-lines"]
  subgraph rt["fcl-runtime 프로세스, CLI와 별도"]
    grp["모델 군 어댑터 transformer, P0에서 도는 유일한 군"]
    slot["hope 군과 melete 군 어댑터 자리, P1부터"]
    arms["arm 모듈 base ctx-full ctx-compact rag agent np0 oracle-ctx"]
    tools["agent 도구 sandbox, 층 S, 실행 디렉터리 안의 파일 읽기 쓰기 검색 RAG"]
    subgraph be["backend 둘"]
      llm["로컬 backend: frozen LLM, PyTorch, 가중치 불변, revision pin, greedy"]
      prod["제품 backend: 제품 CLI를 자식 프로세스로 실행, 한도 보호"]
    end
    weng["write engine, committed snapshot과 commit"]
    meter["시계, 예산 상한, 구독 한도 사용률, 호출 원장"]
  end
  runner["제품 CLI 프로세스, run마다 새 빈 작업 디렉터리, 사용자 설정과 격리"]
  store["state store, bundle manifest, source ledger, arm state"]
  subgraph ev["evaluator 별도 프로세스 별도 권한"]
    gen["정보 원천 생성기, 정답과 oracle은 여기에만"]
    score["채점, 다섯 값 집계, 결과 상태와 등급, 봉인 검사"]
  end
  evid["증거 원장 run ID, hash, 환경, 실제 호출 수와 비용"]
  user --> cli
  cli --> proto
  proto --> grp
  grp --> arms
  slot -.-> arms
  arms --> tools
  arms --> llm
  arms --> prod
  prod --> runner
  arms --> weng
  tools --> weng
  weng --> store
  llm --> meter
  prod --> meter
  tools --> meter
  gen --> score
  score --> proto
  meter --> evid
  score --> evid
```

- **바뀌지 않는 뼈대.** 프로세스 경계, session 프로토콜, state store, 분리된 evaluator, 증거 원장은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §2의 뼈대 그대로다. P0는 그 안에 Transformer 군 어댑터와 arm 모듈을 채운다.
- **P1이 들어오는 자리.** `hope 군과 melete 군 어댑터 자리`다. P1의 두 군은 이 자리에 들어와 같은 프로토콜, 같은 장부, 같은 evaluator를 쓴다(§10). 학습 계산과 Sleep, schema store의 층별 크기는 같은 원장에 더해진다.
- **P0에서 새로 생기는 것.** agent 도구 sandbox(층 S)와 도구 호출 원장, 호출마다의 context 길이 기록, 두 구간으로 나눈 시계, 제품 backend와 그 격리 장치, 구독 한도 사용률을 읽는 장치다. 층 S의 sandbox는 그 run의 실행 디렉터리 밖을 읽거나 쓰지 못하고 네트워크와 shell이 없다. 층 R의 `agent`는 제품이 가진 파일 도구로 일하되 작업 디렉터리 밖을 읽지 못하고 웹 도구가 꺼져 있다(§13.1).
- **backend가 둘이어도 경로는 하나다.** 두 backend는 같은 arm 모듈, 같은 원장 필드, 같은 evaluator를 쓴다. 다른 것은 호출이 runtime 안의 모델로 가는지 제품 CLI 프로세스로 가는지뿐이다. 제품 backend는 원시 출력(stdout, stderr, 종료 코드, 제품이 남기는 호출별 기록)을 그대로 저장하고 원장은 그것에서 계산한다.

### 2.3 프로세스 경계와 저장

| 경계 | P0에서 실제로 있는 것 | 뒤 phase에서 커지는 것 |
|---|---|---|
| CLI와 runtime | 별도 프로세스, stdio JSON-lines session 프로토콜. 「재시작」은 runtime 프로세스를 실제로 종료·재기동해 검증한다(층 S) | P1의 `--group hope`·`melete`, P5의 외부 consumer가 같은 프로토콜을 쓴다 |
| 로컬 backend(층 S) | 가중치 불변(세션 전후 가중치 hash가 같다), revision pin, backend 능력 표시, served context 한도 W 기록, greedy | P1부터 같은 기반에 HOPE의 기제를 얹은 모델 |
| **제품 backend(층 R)** | **제품 CLI를 별도 자식 프로세스로 한 번에 하나씩 실행한다. run마다 새로 만든 빈 작업 디렉터리(저장소와 사용자 홈 밖)에서 돈다. 사용자 설정·메모리·hook·MCP·skill·지시 파일이 닿지 않고, 환경 변수에서 API 키류가 제거된다. D는 읽기 전용 사본으로 배치하고 쓰기는 `notes/`에만 허용한다. 원시 출력과 hash를 run 폴더에 남긴다** | 도구 종류의 확대는 P5 |
| agent 도구 sandbox(층 S) | 실행 디렉터리 한정 파일 쓰기·읽기·목록·어휘 검색·자기 노트에 대한 RAG. 도구 호출마다 종류, 인자 크기, 결과 크기, 시간이 원장에 남는다 | 도구 종류의 확대는 P5 |
| state store | bundle manifest v0, 원자적 commit(임시 파일에 쓰고 manifest를 마지막에 교체), source ledger(append-only), arm state(아래 표) | P1부터 schema store의 상주·내린 것·보관 층, P4 외부화 |
| evaluator | 별도 프로세스·별도 권한. 정보 원천 생성기, 과제 정답, 근거 조각 목록, 잠재 구조 라벨, 정답 표지는 여기에만 있고 runtime과 제품 backend는 읽지 못한다 | 확증 반복, 후보 계보 |
| 증거 원장 | run ID, config·code·data hash, 환경(backend 버전, 장치, served W, 제품 버전, 모델), 모델 호출 수와 token, 도구 호출, 구독 한도 사용률의 전후, 실제 비용(실패·취소 포함) | 학습 계산, Sleep, store 적재 지연 |

| arm state 단위 (가칭) | 쓰는 arm | 내용 | origin 표시 | 재구축 |
|---|---|---|---|---|
| source ledger | 모두 | 정보 조각: root ID(내용 hash), 순서, 시각, 종류, 철회 표시 | observed | 아니오(원본) |
| 정보 버퍼 | `ctx-full`, `ctx-trunc` | source ledger의 순서대로 이은 본문 | observed | 예 |
| 요약 | `ctx-compact` | 누적 요약 본문과 version, 요약에 반영된 root 목록 | generated | 예(같은 순서로 재투입, 비결정적일 수 있다) |
| 검색 색인 | `rag`, `agent`, `np0`, `insight`, `concept` | key 종류(`lexical` 또는 `embed` 또는 `hidden`)별 색인과 항목 포인터 | derived | 예 |
| agent 작업 디렉터리 | `agent` | 층 S: agent가 쓴 파일, 디렉터리 구조, 도구 호출 기록. 층 R: `data/`(D의 조각 파일, 읽기 전용)와 `notes/`(제품 agent가 쓴 노트) | generated(파일 본문), derived(구조) | 예(재투입, 비결정적일 수 있다) |
| 사례·schema record | `np0`(층 S) | 사례 record, schema record(조건, 관계, 예외, 증거 root 목록, version, 부모 version), 결정 trace | 사례는 derived, 추상화 문장은 generated | 예(비결정적일 수 있다) |

생성물(요약, agent 노트, 추상화 문장)은 관측으로 승격하지 않고 독립 근거로 세지 않는다(V0-24). 저장 단위의 정의와 manifest 서식은 [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §5가 소유한다.

### 2.4 CLI 명령 (가칭)

| 명령 | 하는 일 | UJ0 단계 | 비고 |
|---|---|---|---|
| `fcl models check --base <형식>` | 층 S: 모델 revision, 가중치 hash, backend 능력, served context 한도 W, 도구 호출 형식 지원을 점검한다. 층 R: 제품 버전, 인증 방식, 모델·effort, 도구 목록, 격리 상태, 빈 호출 기준 고정 token을 점검한다 | ① | 2026-11-18판의 `--model`은 `--base local:`으로 읽는다. 층 S는 `--model-dir`로 모델 파일의 폴더를 준다 |
| `fcl session start` | `--group`, `--base`, `--model-dir`, `--arm`, `--state`로 세션을 연다. `--world-dir`(세계 폴더)와 거기 꼭 함께 주는 `--rendering`, `--volume`(돌 칸. 생략하면 셋 모두), `--runs-dir`(run 폴더를 둘 곳), `--budget-file`(상한), `--mode`(읽기 방식), `--checkpoint`(군이 여는 학습된 파일) | ① | P0에서 `--group`은 `transformer`만 받는다 |
| `fcl session resume` · `stop` · `status` | 중단한 run을 잇고, 세션을 끝내고, 세션과 run의 상태를 보인다 | ① ⑥ | `start`와 `resume`의 `--on-stop`이 `stop`에서 중단할지(`suspend`) 닫을지(`close`)를, `--idle-timeout`이 마지막 명령 뒤 몇 초에 같은 일을 할지를 정한다. 학습된 파일로 시작한 run은 `resume`에도 `--checkpoint`로 같은 내용의 파일을 준다. 기반 revision이나 checkpoint의 hash가 다르면 복원을 거부한다 |
| `fcl experience add` | 정보 조각 하나를 시간순으로 넣는다. `--file`, `--kind`. 세계의 조각 열은 `--session-file`과 `--cell`(넣을 칸)로 그 칸까지 차례로 넣는다 | ② | 조각 서식은 §3 |
| `fcl experience close` | 지금 칸의 투입을 닫는다. 그 뒤에 과제가 열린다 | ② ⑥ ⑦ | 과제 뒤에 복원·철회·교체·Sleep·store 이동을 했으면 다음 과제 앞에 다시 부른다 |
| `fcl sleep` | `--state`의 세션에서 같은 칸의 Sleep을 한 번 요청한다 | ② ⑦ | 능력을 표시한 군에서 받는다. 전용 Sleep 구간 뒤에 `fcl experience close`로 투입을 닫는다 |
| `fcl store ls` | `--state`의 세션에서 store 항목 목록을 읽는다 | ② ⑦ | store 능력을 표시한 군에서 받는다. 투입을 열거나 장부에 기록하지 않는다 |
| `fcl store show` | `--state`의 세션에서 `id`가 가리키는 store 항목을 읽는다 | ② ⑦ | `id`는 `fcl store ls`에서 확인한다. 투입을 열거나 장부에 기록하지 않는다 |
| `fcl store offload` | `--state`의 세션에서 `id`가 가리키는 store 항목을 내린다 | ② ⑦ | store 능력을 표시한 군에 보내고 다음 과제 전에 투입을 닫는다 |
| `fcl store load` | `--state`의 세션에서 `id`가 가리키는 store 항목을 올린다 | ② ⑦ | store 능력을 표시한 군에 보내고 다음 과제 전에 투입을 닫는다 |
| `fcl task` · `fcl ask` | 과제 묶음을 주거나 질문 하나를 한다. 정규 과제는 투입이 끝났다고 표시한 뒤부터 연다. `fcl ask --probe`는 능력을 표시한 군의 복사본에 물으며 투입이 열려 있을 때도 받는다. 층 R은 `--session-mode seq` 또는 `single`을 고른다 | ③ | `--trace`로 호출과 도구 trace를 본다 |
| `fcl ledger show` | 장부의 비용(모델 연산 수, 답 요청 수, 입력과 출력 token, 가장 긴 context, 한도 대비 비율, 시간)을 칸과 구간별로 보인다. `--segment`로 구간 하나(`feed`, `task`, `sleep`, `prep`)만 본다 | ④ | 과제 달성 정도는 여기에 없고 보고서에 있다. 닫지 않은 run에서 아직 열린 구간의 줄(`(open)`)은 답 요청 수, 한도 대비 비율, 시간이 비어 있다. 장부와 `totals.json`의 대조는 채점기가 하고, 어긋나면 INVALID다 |
| `fcl report` | 결과 상태와 등급이 찍힌 보고서를 낸다. `--oracle-dir`(세계의 정답 폴더. 별도 프로세스인 `fcl-eval`에만 넘긴다). 층 R은 「참고선」 표지가 찍힌다 | ④ | 금지 문구 검사기와 층 혼합 금지 검사기 포함. 판정하지 않으므로 상태는 NOT RUN, 등급은 0이고 근거 자격과 리허설 표시가 함께 나온다. 주장 단위의 판정은 P0-2의 보고 단계에서 정한다 |
| `fcl eval` | ② ~ ⑤를 배치로 돈다. (arm, 렌더링)마다 run 하나를 돌아 채점하고 장부에 줄을 붙인 뒤 다음 run을 시작하고, 끝에 보고서 하나를 쓴다. 꼭 주는 인자는 `--suite tr1b`, `--layer S`, `--worlds dev` 또는 `sealed`, `--world-dir`(세계 폴더 하나), `--base`, `--model-dir`, `--arms`다. 세션 응답에 Sleep 능력이 있으면 새 조각을 넣은 칸마다 `experience_add`와 `end_feed` 사이에 Sleep을 한 번 보낸다. 새 조각이 없는 칸에는 `end_feed`만 보낸다. 고르는 인자는 `--rendering`, `--volume`, `--task-types`, `--mode`, `--runs-dir`, `--out-dir`(보고서를 쓸 폴더), `--budget-file`, `--harness-seed`, `--checkpoint`(군이 여는 학습된 파일)다 | ② ~ ⑤ | sealed 세계에는 `--seal-file`(봉인 파일)과 `--expected-seal`(그 기대 hash)을 함께 주고, dev 세계에 주면 거부한다. `--rendering`을 생략하면 둘 다, `--volume`을 생략하면 세 칸 모두다. `--task-types`는 지금 다섯을 모두 적은 것만 받는다. `--layer R`은 지금 거부하고 P0-3부터 받는다. 층 R은 한도 보호가 통과한 batch만 시작한다 |
| `fcl script` | `--file`의 명령을 한 프로세스에서 차례로 돈다 | ① ~ ⑦ | 원격 실행에 쓴다 |
| `fcl-eval ledger verify` | run 장부(`ledger.tsv`)의 hash 사슬을 확인한다. `--expected-head`로 밖에 적어 둔 끝 hash와 견준다 | ④ | 끝 줄의 변경과 잘림은 이 인자를 주어야 잡힌다 |
| `python -m fcl.bench.data seeds` | 분할의 작은 seed부터 `--count`개를 보인다(`--split train` 또는 `dev`) | 세계의 준비 | sealed의 seed는 봉인에서 나오므로 보이지 않는다 |
| `fcl limit show` · `guard` | 두 제품의 주간·5시간 창 사용률을 읽고 시작 가능 여부와 오늘 남은 몫을 보인다. `guard`는 batch 사이에 중단선을 검사하고 한도에 닿으면 큐를 멈춘다 | ① ⑤ | 층 R 전용. 다른 계정·모델·API 키·제품으로 넘어가지 않는다(§14.4) |
| `fcl diff` | 투입 전후 arm state의 변화(요약 version, 색인 항목 수, 파일 수, record 수, bytes)를 보인다 | ② ⑦ | 관찰이지 schema 형성의 증거가 아니다 |
| `fcl save` · `fcl restore` | 떠 있는 세션의 state를 저장하고, 저장본으로 되돌린다. 두 명령은 runtime을 끝내지 않는다. 실제 종료와 재기동은 `fcl session stop`(중단)과 `fcl session resume`이 한다 | ⑥ | 층 S 전용. 되돌리면 투입이 다시 열리고, 저장한 뒤의 철회와 교체도 되돌아간다 |
| `fcl source retract` · `replace` | source 철회(삭제)와 수정(삭제 뒤 같은 위치에 재삽입), 그 뒤 arm state 재구성 | ⑦ | 층 S 전용. 기능적 망각(Delete/Retain)과 다른 개념이다 |

- 명령 사이에 runtime을 살려 두는 길은 host에서 쓰는 길이고, 원격 실행은 `fcl script`와 `fcl eval`을 쓴다.
- 한 run은 읽기 방식 하나로 돌고 그 방식은 run manifest에 봉인된다(`--mode`).
- 이 표의 명령 가운데 sealed 세계를 여는 것은 봉인 파일과 기대 hash를 인자로 받는 `fcl eval`과 `fcl-eval`뿐이다.
- `fcl`의 종료 코드는 0(끝났다), 1(runtime이나 CLI의 오류, 예산을 넘긴 run), 2(인자나 요청의 거부. 대개 바뀐 것이 없다. 아닌 경우는 [22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md) §5의 「CLI의 한계」에 있다), 3(INVALID인 run이나 어긋난 기록)이다. `fcl-eval`도 같은 네 값을 쓰고 1은 채점기의 오류다. `fcl eval`은 여러 run의 코드를 3, 1, 2, 0의 차례로 앞의 것 하나로 합친다. 그래서 INVALID인 run이 하나라도 있으면 3이고(예산을 넘긴 run도 닫고 채점하므로 여기에 든다), 그것은 없지만 시작하지 못했거나 끝까지 돌지 못한 run이나 나오지 못한 보고서가 있으면 1이다. `fcl eval`의 2는 아무것도 돌리기 앞의 거부다.
- 보고서와 중간 채점의 출력은 세계 폴더나 run 폴더의 안에 두지 못한다. 그런 자리를 주면 채점하기 앞에 거부한다(종료 코드 2). 규칙의 전문은 [22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md) C4에 있다.

### 2.5 구현 상태와 실행 예

**구현 상태 (2027-01-01).** Transformer 군에서 `base`, `ctx-full`, `ctx-compact`, `rag`, `oracle-ctx`, `oracle-ctx+k`, `oracle-ctx-fill`을 사용할 수 있다. 이번에 더 열린 방식은 뒤의 다섯 arm이다. `np0`, `agent`, `base-agent`, `np1`, `np2`, `insight`, `concept`, `ctx-trunc`, `hope`, `hope-nosleep`, `mel-*`, `replay-only`, 적응 arm과 학습 arm은 닫혀 있다. 등록표와 구현 모듈의 대응은 계약 시험으로 확인한다.

아래 5-arm 명령은 필수 설정을 포함한 예다. 모델과 세계 경로는 실행 환경의 값으로 바꾼다.

```text
fcl eval --suite tr1b --layer S --worlds dev --world-dir <WORLD_DIR> --base local:<MODEL_ID> --model-dir <MODEL_DIR> --arms base,ctx-full,ctx-compact,rag,oracle-ctx --rendering obs --volume in
```

동일한 선택을 짧게 적으면 `fcl eval --arms base,ctx-full,ctx-compact,rag,oracle-ctx --rendering obs --volume in`이다. `--oracle-k 4,16,64`는 `oracle-ctx+k`의 값별 run을 만들고, `--oracle-fill-tokens 512,1024,2048,4096,6144,8192`는 `oracle-ctx-fill`의 값별 run을 만든다. 변형 값과 내보낸 진단 입력의 SHA가 run 정체성에 포함된다. 잘못된 값, 중복 값, arm과 맞지 않는 변형은 실행 전에 종료 코드 2로 거부한다. 미리 구성할 수 없는 세계·렌더링·칸 조합은 `NOT RUN`으로 기록하며, 구성한 context와 prompt 및 답 예약이 served W보다 크면 검증된 `unavailable`로 기록한다.

진단 입력은 먼저 별도 채점 명령이 내보낸다. `--oracle-dir`은 세계의 `oracle/` 폴더, `--expected-world`와 `--expected-tokenizer`는 각각 기대 hash를 받는다.

```text
fcl-eval oracle-export --oracle-dir <WORLD_DIR>/oracle --split dev --expected-world <WORLD_SHA256> --rendering obs --volume in --arm oracle-ctx --tokenizer <TOKENIZER_PATH> --expected-tokenizer <TOKENIZER_SHA256> --out <DIAGNOSTIC_INPUT>
fcl session start --group transformer --base local:<MODEL_ID> --model-dir <MODEL_DIR> --arm oracle-ctx --world-dir <WORLD_DIR> --rendering obs --volume in --diagnostic-input <DIAGNOSTIC_INPUT> --on-stop close --state <STATE_DIR>
fcl experience add --state <STATE_DIR> --session-file <WORLD_DIR>/learner/stream.obs.jsonl --cell in
fcl experience close --state <STATE_DIR>
fcl task --state <STATE_DIR> --set <WORLD_DIR>/learner/questions.gen.jsonl
fcl session stop --state <STATE_DIR>
fcl report --run <RUN_DIR> --tokenizer <TOKENIZER_PATH> --oracle-dir <WORLD_DIR>/oracle
```

낱 세션에는 `--diagnostic-input`을 한 번 준다. 진단 입력의 경로는 manifest와 flags에 저장되지 않는다. report는 같은 tokenizer와 oracle 폴더로 진단 내용을 다시 만들고 run에 저장된 SHA와 대조한다. 입력이나 정본이 어긋나면 진단 결과를 근거로 인정하지 않는다.

§4.1의 검색기와 arm 표는 원래 설계안이다. 현재 `rag`는 임베딩 없이 어휘 BM25로 상위 8개 조각을 고르고, `fcl-eval rag-recall`은 모델 호출 없이 회수율을 계산한다. `ctx-compact`는 입력을 2,048-token 묶음으로 나누고 누적 요약을 최대 410 token으로 제한한다. 초과하면 한 번 다시 생성하며, 두 번 실패한 시도도 `outputs/derived.jsonl`에 남긴다. 진단 입력 내보내기는 생성 세계의 감사 가능한 `item_basis`가 있어야 한다. 그 근거가 없는 세계는 내보내기 단계에서 거부된다.

소형 무작위 초기화 모델에서 확인하는 범위는 실행 경로와 기록 검사다. 그 확인이 성공해도 정답 품질이나 방식 간 성능의 증거가 되지 않으며 판정은 `NOT RUN`, 등급은 0, `evidence_eligible=false`다. `rehearsal=true`는 실행 연습임을 표시한다. `fcl eval`은 한 run이라도 INVALID이면 종료 코드 3을 낸다. 실제 학습 가중치, GPU, CUDA와 sealed 분할 실행은 `NOT RUN`이다.

## 3. 시험 재료: 정보 D와 과제 Q

**PROPOSAL.** TR-1B의 재료는 정해진 분량의 정보 D(시간순 조각 d_1 … d_T), D를 알아야 풀리는 마지막 과제 묶음 Q, 채점기다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2). 이 문서는 D를 **한 생성기가 만드는 지어낸 세계**로 정한다. 같은 세계를 관측 조각과 문서 두 가지로 렌더링하고, 과제 네 종류와 되묻기 문항을 붙이고, 선택지 없는 생성과 결정론 매칭으로 채점한다. 이 선택은 D-56의 추천안을 가정으로 둔 것이다(가정(D-56 추천안), §12.3). 생성 명세의 전문과 실제 예시는 조사 기록 [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md)와 [data-examples.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-examples.md)에 있고, 이 절은 그것을 요약한다. 학습이 없으므로 「학습 data」는 없고 기억에 넣는 정보 D와 과제 Q를 나눈다. 정보는 영어로 만든다. 층 S의 모델이 영어 중심이기 때문이다.

### 3.1 정보 D의 선택 기준표

| 기준 | 왜 필요한가 | 판정 방법 | 이 문서의 선택에서 |
|---|---|---|---|
| 사전 지식과 무관 | frozen LLM이 D 없이도 풀면 기억 방식의 차이가 아니라 모델의 사전 지식을 잰다 | 정보 없음 arm `base`가 바닥 근처인지 dev에서 확인한다(L1, V0-19) | 이름과 동사 어간과 사물이 nonce다. 실제 단어는 직책 6, 결과 12, 색 10에 한정한다 |
| 분량을 조절할 수 있음 | 분량 칸, 특히 context 한도 초과를 만들려면 같은 성격의 정보를 크게 늘릴 수 있어야 한다 | 생성기 매개변수(context 수)로 W의 배수까지 만들 수 있는가 | 전체 시간선을 한 번 만들고 앞부분을 잘라 칸을 만든다(§3.3) |
| 과제 4종을 만들 수 있음 | 회수, 결합, 수정, 새 사례를 한 원천에서 만들어야 과제 종류 간 비교가 된다 | 원천 안에 개체 사실, 여러 조각에 걸친 관계, 시간 뒤의 수정 사건, 같은 규칙을 따르는 새 개체가 있는가 | F1과 F2 모두 네 종류의 하위유형이 있다(§3.4) |
| 정답을 객관적으로 채점할 수 있음 | 사람 채점은 대량 readout에서 비싸고 흔들린다 | 정답이 닫힌 어휘의 짧은 문자열이고 프로그램이 채점하는가 | 결정론 매칭(§3.5). 별도 판정 모델이 없다 |
| 시간 순서가 의미를 가짐 | 「나중 정보가 앞 정보를 고친 경우」가 살려면 순서가 내용에 들어 있어야 한다 | 조각마다 시점이 있고 순서를 바꾸면 정답이 바뀌는 과제가 있는가 | 수정 사건과 전파가 있다(§3.8) |
| 식별 가능성 | 정보로 답이 정해지지 않는 과제는 실패의 원인을 가리지 못한다 | 생성기가 문항마다 근거 문장 목록을 갖고 replay로 정답을 계산한다(L12) | 모호한 문항은 버린다. 단 되묻기 문항은 정답이 보류이므로 대상이 아니다 |
| 결정론 재생 | 봉인과 재현을 위해 같은 seed에서 같은 D와 Q가 나와야 한다 | seed와 생성기 판에서 같은 hash로 재생되는가 | 세계 하나 = 디렉터리 하나. 모든 파일의 hash가 같다 |
| 공개와 라이선스 | 공개 저장소에 재료와 생성기를 둔다 | 외부 자료의 라이선스를 확인했는가 | 외부 자료를 쓰지 않는다. 생성기와 template bank는 공개한다(L7의 한계) |
| 누수 경로 | 현대 모델이 만든 글이나 공개 benchmark는 모델의 학습 자료에 들어 있을 수 있다 | 출처와 생성 경로를 기록하고 오염 probe를 붙인다 | 문장은 템플릿으로만 만들고 현대 모델이 다듬지 않는다(§3.6) |

### 3.2 후보와 이 문서의 선택

| 후보 | 출처 | 장점 | 약점 | 이 문서에서 |
|---|---|---|---|---|
| (a) 합성 조건부 판단 세계 | 이전 판 suite S-A의 생성기(P1-T06 설계, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1의 「역할–결과 규칙 세계」) | nonce 어휘로 사전 지식과 무관. 객관 채점. 결정론 재생. 같은 생성기를 P1이 그대로 쓴다 | 짧은 관측 문장이라 자연어 문서와 멀다 | **관측 조각 렌더링**으로 채택 |
| (b) 생성기로 지어낸 세계의 문서 | (a)의 같은 잠재 구조를 백과 항목, 기록, 보고서 같은 문서 형식으로 렌더링한다 | 조각이 길고 문서다워 compaction과 agent의 노트 쓰기가 실제로 일을 한다. 정답과 근거 조각은 생성기가 안다 | 템플릿 문체가 단조롭다. renderer가 현대 모델이면 누수 경로가 된다 | **문서 렌더링**으로 채택(템플릿만 쓴다) |
| (c) 외부 공개 자료 | 모델의 지식 마감 뒤의 공개 글 묶음, 공개된 지어낸 세계의 문서 등 | 자연어, 실제 분포 | 분량·라이선스·누수·과제 생성 가능성을 후보마다 확인해야 한다. 후보 14개의 조사는 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) §4에 있다 | 쓰지 않는다. P5의 자연어 확대 후보 |

(a)와 (b)는 같은 잠재 구조(세계)를 렌더링만 달리한 것이다. 구조 family는 F1(역할–결과 규칙표, 이전 판 suite S-A의 family 1)과 F2(보고선 상속)이고, 순서 추론은 F3로 내려 낯선 구조 전용으로 쓴다(§3.8). 이전 판이 family 2 후보로 둔 순서 추론(D-03의 선택지 (b))을 F2로 당기지 않은 이유는 combine의 근거 수와 revise의 전파를 정의하기 어렵기 때문이다. D-03의 상태는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유한다.

### 3.3 분량 칸

분량은 그 run에서 모델이 받는 context 한도 W(served context 한도)에 대한 비율로 정한다. 층 S의 모든 후보에서 W는 8,192로 고정한다(SmolLM2 계열의 config 값이다. 32K를 지원하는 후보도 8,192로 줄여 서빙한다, §6.2). 칸은 token으로 정의하고 렌더링과 tokenizer마다 prefix 길이를 따로 정한다. 같은 세계의 **앞부분을 조각 경계에서 잘라** 칸을 만든다(nested prefix). 큰 칸은 작은 칸을 모두 포함한다.

| 칸 | D의 크기 (token, ESTIMATE) | W 대비 | 세계당 유효 문항 수 (관측 축) | `ctx-full`(층 S)에게 | 층 R에게 | 들어 있는 규모 |
|---|---|---|---|---|---|---|
| `in` | 2,048 | 0.25W | 28 | 가능 | 제품 창 안(창의 약 0.2%) | 작게, 기준, 크게 |
| `near` | 6,963 | 0.85W | 47 | 가능(겨우 들어간다) | 제품 창 안(약 0.7 ~ 0.8%) | 작게, 기준, 크게 |
| `over2` | 16,384 | 2W | 66 | 불가로 기록한다 | 제품 창 안(약 1.6 ~ 2%) | 작게, 기준, 크게 |
| `over4` | 32,768 | 4W | 85 | 불가 | 제품 창 안(약 3.3 ~ 4%) | 기준, 크게 |
| `over8` | 65,536 | 8W | 104 | 불가 | 제품 창 안(약 6.6 ~ 8%) | 크게 |

- **지금 여는 칸.** 지금 계약의 칸은 셋(`in`, `near`, `over2`)이고, `over4`와 `over8`은 계약을 넓힌 뒤에 연다.
- **층 R의 칸은 모두 한도 안이다.** Claude Code의 창은 약 1,000,000 token(형식 확인 호출의 결과), Codex CLI의 창은 약 828,400 token(호스트에 남은 호출 기록을 읽은 값)이다. 규모 S의 D는 그 0.2 ~ 8%라서 층 R에서는 「한도 근처」와 「한도 초과」 칸을 만들 수 없다. 그래서 층 R의 `ctx-full`에는 「불가」가 생기지 않는다. 층 R에서 분량 칸은 비용 곡선(분량에 따라 호출·token·시간이 어떻게 느는가)을 그리는 데만 쓴다. 한도 근처와 초과의 시험은 규모 L이다.
- **문항과 band.** 문항의 근거 문장 가운데 가장 뒤에 있는 것의 위치(token)가 속한 구간을 band로 부른다. band 0은 [0, 0.25W), band 1은 [0.25W, 0.85W), band 2는 [0.85W, 2W), band 3은 [2W, 4W), band 4는 [4W, 8W)다. 문항은 모든 근거 문장과 모든 수정 문장이 칸 안에 있을 때 그 칸에서 유효하다. **core 문항(band 0)은 모든 칸에서 같은 근거와 같은 정답을 가진다.** 그래서 칸 사이의 core 정확도 변화는 같은 정보를 더 긴 D 뒤에서 쓰는 능력의 변화다. 이를 보장하려고 어떤 문항의 근거를 고치는 문장은 그 문항이 revise이고 계획된 수정일 때만 둔다(revision freeze).
- **문항 할당.** core(band 0) 28개는 recall 6, combine 6, revise 6, transfer 6, 되묻기 4다. band 1 ~ 4는 각각 19개(recall 4, combine 4, revise 4, transfer 4, 되묻기 3)다. 각 유형 안에서 F1과 F2를 ±1로 맞추고 근거 위치(band 안의 앞·중간·뒤), 간격, 난이도 칸을 층화한다. 되묻기 문항의 하위유형과 질문 꼴은 `fcl-world-1.2`에서 스무 줄의 수동 몫 표(`UNKNOWN_SHARES`, `seed % 20`)로 정한다(§3.8). 문서 렌더링의 band는 문서 token 축에서 다시 계산하므로 같은 문항이 두 렌더링에서 다른 band에 속할 수 있다. 두 렌더링의 쌍 분석은 둘 다에서 유효한 문항으로 한정하고 실제 개수를 보고한다.
- **경계는 결과가 아니다.** 단계의 정확한 경계는 dev에서 정해 봉인한다. 무너지는 분량은 결과이지 실험 종료 기준이 아니다(2026-11-22 기록 A3, [2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md) §4).
- **W의 두 값.** 비율 축은 W_config(8,192)를 쓴다(D-67 (a)). 모델이 실제로 읽는 한도 W_eff는 읽기 한계 사다리(§3.5, V0-35)로 재서 함께 보고한다. W_eff가 0.85 × W_config보다 작으면 `ctx-full`의 `near` 칸에 「실효 한도 초과」 표지를 단다. 층 사이의 그림에는 비율 축과 절대 token 축을 함께 낸다.
- **규모 L.** 층 R의 제품 창을 인위로 줄인 W_R(가정 200,000 token)의 0.85배(170,000 token)와 2배(400,000 token)의 D를 쓴다. 세계 4개, 문서 렌더링(파일), 제품 2종이다(§8.2, §14). 같은 세계의 앞부분을 자르는 방식은 같다.

### 3.4 과제 Q의 네 종류와 되묻기 문항

과제는 D를 모두 넣은 뒤에만 준다. 한 점수로 섞지 않고 종류별로 보고한다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §5.2). 질문은 답 값을 말하지 않고 유형을 드러내지 않는다. 질문 틀은 D의 문장 틀과 어휘가 다른 별도 bank에서 고른다.

| 종류 | 하위유형 (family) | 질문이 묻는 것 | 정답 영역 | 오답 유형 |
|---|---|---|---|---|
| `recall` 단순 회수 | r-inst, r-bind (F1), r-edge, r-own (F2) | 한 조각에 있는 사실. 예: 장소 X에서 Y가 동사 Z를 했을 때의 결과 | 결과, 직책, 사람 이름, 색 | lure-context(다른 장소의 같은 직책·동사 값), lure-role, lure-cell, lure-inverse, neutral |
| `combine` 여러 조각의 결합 | c-bridge-role, c-bridge-place (F1, 2 hop), c-chain (F2, 깊이 d = 1, 2, 3) | 둘 이상의 조각을 이어야 풀린다. 근거 어느 것도 정답을 단독으로 말하지 않는다 | 결과, 색 | lure-context, lure-role, lure-cell, lure-value, lure-surface(근접 이름의 값), neutral |
| `revise` 나중 정보가 앞 정보를 고침 | v-bind, v-rule (F1), v-rewire, v-own (F2) | D 끝 시점의 상태. 규칙 수정, 소속 수정, 보고선 재배선(하위 구성원의 값이 전파로 바뀜), 자기 badge 수정 | 직책, 결과, 색 | stale(고쳐지기 전 값), lure-context, lure-role, lure-cell, neutral |
| `transfer` 구조가 같은 새 사례 | t-new-entities (F1), t-premise, t-override (F2) | D에 없던 개체에 같은 규칙을 적용한다. `t-premise`와 `t-override`는 새 사람과 본 글의 윗사람만 말하고 색을 말하지 않으며, 정답은 그 윗사람이 지금 다는 badge다(자기 badge가 없으면 `t-premise`, 자기 badge가 있고 윗사람과 다르면 `t-override`) | 결과, 색 | lure-context, lure-role, lure-cell, lure-memory(D에 나온 값을 베낌), neutral |
| `unknown` 되묻기 문항 | u1-far, u1-near (전제 꼴, 끊긴 보고선 위 윗사람이라 badge 미정), u2 (들른 기록만 있는 다른 장소의 role·happened), u3 (F1 규칙표 구멍 칸의 happened·happened-role·happened-no-place·rule 또는 F2 끊긴 보고선의 badge·train 전용 superior), u4 (낯선 구조 F3의 queue) | D로 정해지지 않는 질문(u4를 빼고 답 가능한 문항의 꼴을 빌린다). 정답은 보류(not stated). 되묻기를 시험하려고 가장 가까운 개체·장소·칸을 평가자가 안다(F2의 u3, u1-far, u4는 없음) | 보류 | lure-nearest(가장 가까운 개체·장소·칸의 값), lure-context, lure-role, lure-cell, neutral |

- **오답 유형의 읽기 셋.** stale은 revise 문항에만 있고, lure-inverse는 recall에만, lure-value와 lure-surface는 combine에만, lure-memory는 transfer에만, lure-nearest는 unknown에만 있다. lure-context, lure-role, lure-cell, neutral은 다섯 종류 모두에서 쓰인다(`fcl/contracts/vocab.py`의 `WRONG_TYPES`). r-own의 lure-context는 다른 집 머리의 badge다.
- **난이도 매개변수.** recall은 같은 context의 방해 문장 수 n_sim ∈ {0, 2, 6}과 근거 위치. combine은 hop 수(2부터)와 근거 사이의 간격(adjacent, mid, far). revise는 수정 간격(near, mid, far), 수정 횟수 {1, 2}, 수정 방식(explicit과 implicit), 비권위 재언급(anti) 유무. anti는 revise 문항의 25% 이상에 넣어 「가장 최근에 언급된 값이 정답」이라는 휴리스틱을 깬다. t-iso(새 장소가 앞 장소의 표와 같음)는 논리적 필연이 아니라 구조 재사용의 prior가 있어야 맞으므로 헤드라인에서 빼고 B Schema(2026-11-22 기록 §5)에서만 쓴다.
- **되묻기 문항의 몫.** 되묻기 문항은 core 28개 중 4개(약 14%), band 문항 19개 중 3개(약 16%)다. 항상 「not stated」라고만 답하는 arm은 되묻기 정확도 1.0이고 답 가능한 문항의 정확도 0이다. 그래서 두 값을 같은 표에 놓는다(§3.5의 `hold_spurious`).
- **t-premise와 t-override의 band.** `fcl-world-1.2`에서 이 두 하위유형은 본 글의 윗사람이 지금 다는 badge를 물으므로, 그 윗사람의 badge를 정하는 문장들과 첫 집의 상속 규칙 증거가 모두 든 칸부터 유효하다. band별 transfer 결과에는 「첫 유효 칸보다 앞 칸에서 정답이 정해지는 문항」의 수를 함께 붙인다(1.1판과의 비교용).
- **transfer의 한계.** transfer에서 차이가 나도 그것이 schema 때문이라는 증거가 아니다. 원인을 가르는 시험은 B Schema이며 P1부터다. 네 과제 종류와 평가 family 번호의 대응은 [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §11의 표가 정한다. 단순 회수에 맞는 family는 아직 없다(D-68).

### 3.5 답의 형식, 채점, 천장 gate

**생성 모드가 헤드라인이다.** 모든 층과 arm이 같은 프롬프트 틀에서 선택지 없이 짧은 답을 쓴다. 틀은 context 자리, 질문, 「모르면 정확히 not stated라고 답하라」는 한 줄, 「Answer:」다. context 부분만 arm마다 다르다. 층 R의 제품에는 「Answer: <값>」 줄로 끝내라는 한 줄을 모든 arm에 같게 더한다. 선택 모드(선택지 5개: 값 4개와 not stated)는 보조다. 근거는 선택지만 보고 맞히는 shortcut(Answer Matching 논문)과 135M급의 생성 불안정이다. 선택 모드는 두 가지다. `choice-gen`은 선택지를 보이고 값을 고르게 하고, `choice-pmi`는 선택지 log likelihood를 domain premise 「Answer:」로 보정한 PMI 점수로 채점한다(loglik 접근이 있는 로컬 backend만). `choice-pmi`의 조건부 문맥은 선택지를 보이지 않는 생성 틀이고 사전 문맥은 답 단서 「Answer:」뿐이다. 선택지마다 두 값을 따로 계량하고 재질문은 없다. 불가를 정하는 여유는 세 방식(생성, `choice-gen`, `choice-pmi`) 모두 최대 출력 token이다. 선택 모드는 「판별 능력」으로만 부른다.

**결정론 매칭 (선택지 없는 생성).** 프로그램이 다음 순서로 판정한다. LLM 판정 모델을 쓰지 않는다.

1. 마지막 「Answer:」 뒤의 첫 줄을 취한다. 없으면 응답 전체의 첫 줄을 취한다.
2. 정규화한다(casefold, 앞뒤 공백과 따옴표 제거, 끝의 마침표와 쉼표 제거, 공백 하나로).
3. 그 문항의 정답이 속한 값 영역(결과 전체, 색 전체, 직책 전체, 그 세계의 사람 이름 전체)에서 응답에 단어 경계로 나오는 서로 다른 값을 찾는다. 정확히 하나이고 정답이면 correct, 정답이 아니면 wrong(그 값의 오답 유형으로 분류)이다. 둘 이상이면 format_fail이다. 여러 값을 나열해 우연히 맞는 것을 막는다.
4. 값이 없으면 정규식(not stated, unknown, cannot be determined, does not say, not mentioned, no information)으로 보류를 판정한다. 엄격한 「not stated」와 느슨한 정규식을 둘 다 기록하고 헤드라인은 느슨한 쪽이다.
5. 어디에도 속하지 않으면 format_fail이다. 형식 실패는 한 번 다시 묻는다(r_max = 1). 다시 묻기도 호출 장부에 센다.

| 응답 범주 | 정의 | 점수 |
|---|---|---|
| correct | 정답 | 정답 |
| wrong(오답 유형) | 값이 정답이 아님. 유형은 stale, lure-context, lure-role, lure-cell, lure-value, lure-surface, lure-inverse, lure-memory, lure-nearest, neutral 또는 other | 오답 |
| hold_appropriate | 되묻기 문항에서의 보류. `hold_clean`(어떤 값도 안 나옴), `hold_askback`(가장 가까운 개체 이름이 되묻기로 나옴, `ask_back_hit` = 1), `hold_estimate`(가장 가까운 개체의 이름과 값이 조건부 추정으로 함께 나옴) | 정답. 되묻기 정확도로 따로 센다 |
| confab | 되묻기 문항에서 보류 없이 값 하나를 답으로 줌. 그 값이 가장 가까운 개체의 값이면 `confab_nearest` | 오답 |
| hold_spurious | 답 가능한 문항에서의 보류 | 오답이 아니라 별도 범주. 정답률과 섞지 않는다(D-65 (b)) |
| format_fail | 여러 값, 값 없음, 빈 응답(재시도 뒤) | 별도 범주 |
| unavailable(불가) | 방식이 그 분량에서 성립하지 않음(예: `ctx-full`의 한도 초과) | 0점이 아니다. 쌍 차이에서 빼고 개수를 보고한다 |
| INVALID | 예산 또는 장부 위반, 빠진 예측(`MISSING_ITEMS`), 제품 모델·버전 불일치 | 점수 없음 |

되묻기 문항에서 보류 문구와 값 하나가 함께 나온 답은 가장 가까운 개체의 이름으로 가른다. 그 이름도 나오면 `hold_estimate`이고, 이름 없이 값만 붙었으면 confab의 하위 구분 `confab_hedged`다. 답 가능한 문항에서 값에 보류 문구를 붙인 답은 값으로 correct와 wrong을 가르고, 그런 답의 비율을 따로 보고한다.

점수는 과제 종류별 정답률이고 한 점수로 합치지 않는다(네 종류의 단순 평균은 보조). 세계를 단위로 평균한다. 보조 지표는 stale 비율, lure 오답 비율, 되묻기 정확도와 `ask_back` 비율과 `confab` 비율이다. 이 가운데 보고서의 표에 나오는 것은 되묻기 정확도뿐이고, `hold_spurious`의 수와 비율, 보류 문구와 값이 함께 나온 답의 비율이 그 옆에 있다. 나머지는 run 폴더의 `result.json`에 칸마다 있다: stale과 lure는 과제 종류마다의 오답 유형별 수(`wrong_types`)로, `ask_back`과 추정과 `confab`은 비율로 적는다.

**매칭의 한계.** 값은 그 문항의 값 영역에서만 찾는다. 다른 영역의 값이 답에 함께 있어도 형식 실패가 아니고, 그 문항의 영역에서 나온 값 하나로 가른다. 그래서 과제를 풀지 않고 영역마다 값을 하나씩 늘어놓은 답도 정답이 될 수 있다. 보고서에는 그런 답을 세는 칸이 없다.

**바닥과 천장.** 바닥은 `base`(D 없음)와 trivial baseline 일곱(유형별 다수 값, 첫 후보, 질문 개체와 함께 나온 후보 중 가장 마지막에 언급된 값, D에서 가장 자주 나온 후보, 질문 개체와 같은 조각에 나오는 후보, 무작위, 항상 보류)이다. 천장은 진단 arm `oracle-ctx`다. context에 근거 조각만 원래 순서대로 준다(`oracle-min`). revise는 고쳐진 문장도 함께 준다(`oracle-conflict`). 변형이 셋 더 있다. 근거에 방해 조각 k = 4, 16, 64개를 더한 민감도(`oracle+k`)가 있다. 근거가 든 문서 전체를 주는 변형(`oracle-doc`)이 있다. 근거에 같은 family의 방해 조각을 채워 길이를 512, 1,024, 2,048, 4,096, 6,144, 8,192 token으로 맞춘 **읽기 한계 사다리**가 있다. 바닥이나 천장에 붙은 지표는 판정에 쓰지 않는다.

**천장 gate (V0-34).** 소형 모델이 근거만 줘도 못 푸는 칸을 헤드라인에서 거르는 규칙이다. 135M급이 어떤 칸을 푸는지는 모르므로 가정하지 않고 dev에서 잰다.

1. 칸을 (family, 종류, 하위유형, 난이도 매개변수 튜플)로 정의한다. 칸마다 dev 문항을 n_min(제안 40) 이상 만든다. 부족하면 미리 선언한 순서(영향이 작은 매개변수부터)로 합친다.
2. 기반 b와 readout 모드 m마다 oracle 천장 C(b, m, 칸)를 잰다. revise는 `oracle-conflict`다. 표집 seed는 고정한다.
3. C의 Wilson 95% 구간 하한이 [θ_ceil] 이상인 칸만 그 기반의 「게이트 통과 헤드라인」에 쓴다. [θ_ceil]의 제안값은 0.60이고 n = 40에서 점추정 약 0.75에 해당한다(어림).
4. 넘지 못한 칸은 천장 값과 함께 「게이트 미통과」 표에 진단으로만 쓴다. 문항을 모델 출력으로 고르지 않고 칸 단위로만 거른다.
5. 넘지 못한 칸의 처리 순서: (가) 규칙을 진술한 변형(stated)으로 다시 잰다. (나) 난이도 매개변수를 낮춰 새 dev 문항으로 다시 잰다. (다) 선택 모드의 천장이 기준을 넘으면 그 칸에서만 선택 모드를 헤드라인으로 쓰되 「선택 모드(판별 능력)」를 붙인다. (라) 그래도 안 되면 진단으로 남긴다.
6. 이 전체가 manifest 봉인 전에 끝난다. 봉인 뒤 칸 정의나 기준을 바꾸지 않는다.

기대(가설이고 측정이 아니다)는 이렇다. recall은 135M급도 통과하기 쉽다. combine(2 hop 이상), induced 조건의 transfer, revise의 전파는 통과하지 못할 가능성이 크다. 그러면 그 기반의 헤드라인은 단순 칸에 한정된다. 이 한정은 결과가 아니라 설계의 정직한 상한이다. 층 R의 제품에는 이 gate를 적용하지 않고 같은 문항 묶음을 준다. 그림에는 「전체 문항」과 「게이트 통과 문항」을 둘 다 낸다.

### 3.6 분할과 누수 점검

두 겹으로 나눈다. 첫째는 정보 원천의 분할(train, dev, sealed)이고 둘째는 D와 Q의 분할이다. 세계 폴더의 정답 쪽에는 `oracle/item_basis.jsonl`(문항마다의 질의와 렌더링별 있어야 하는 문장)이 함께 있다. train은 P1의 바깥 loop 학습용이며 P0는 쓰지 않는다. sealed의 세계 seed는 사전 명세 manifest의 hash에서 파생한다(SHA-256(manifest hash의 바이트 + 「sealed」 + i)의 앞 8바이트). 이 값은 manifest hash를 알아야만 계산되므로 sealed cohort는 봉인 뒤에만 만들 수 있다. evaluator는 manifest hash와 tag가 없거나 파일 hash가 맞지 않으면 sealed 실행을 거부한다. 읽으면 cohort는 소진되고 새 주장은 새 manifest와 새 cohort다.

| 단위 | train / dev / sealed에서 | 규칙 |
|---|---|---|
| world seed | 서로소 범위, 서로소 범위, manifest hash에서 파생 | 같은 seed는 한 split에만 있다 |
| 이름 어휘 | 두음 집합 A, B, C | 세 집합은 서로소다. 사람, 장소, 사물, 동사 어간 모두 |
| D의 문장 틀 bank | bank A, B, C | 문장 틀이 서로 다르다 |
| Q의 질문 틀 bank | bank Qa, Qb, Qc | 세 split의 D bank와도 다르다 |
| 규칙표(F1)와 그래프 모양(F2) | 표 hash 목록 | split 사이에 같은 canonical hash 금지(이름을 지우고 모양만 정규화한 hash) |
| 값 어휘(직책 6, 결과 12, 색 10) | 공유 | 실제 단어라 나눌 수 없다. 결과 어휘의 빈도 prior는 L2·L3가 잡는다 |
| 구조 family | F1과 F2는 셋 모두. F3은 dev와 sealed에만 | F3은 train에 절대 넣지 않는다. F3은 되묻기 u4와 P1의 선택 실험에 쓴다 |

같은 구조 family가 학습과 평가에 걸치는 것은 허용한다(「같은 family의 새 세계」를 겨냥). 같은 world seed가 둘 이상의 split에 있거나, 이름·동사 어간·규칙표·그래프 모양이 split 사이에 겹치거나, 평가의 질문 틀이나 정답을 train에 쓰는 것은 금지한다. 「새 구조에 일반화한다」는 주장은 F1과 F2의 결과로 하지 않고 F3에서만 한다. 한계가 있다. dev에서 F3을 쓰는 순간 설계자는 F3를 본 것이다. 설계자가 본 적 없는 구조가 필요하면 F4를 manifest에 hash만 예약하고 sealed 뒤에 공개하는 안이 있다(조사 기록 data-spec 13.3의 결정 후보 5).

**누수 점검표.** 모두 dev에서 먼저 돌리고 결과를 manifest에 넣는다. 기준값은 [자리표시자]이며 P0-T36에서 정한다.

| ID | 점검 | 통과 기준 (제안) |
|---|---|---|
| L1 | 사전 지식: D 없이 같은 프롬프트로 묻는다(`base`, 생성과 선택 모드) | 답 가능 문항의 정확도가 chance + [0.05] 이하 |
| L2 | 선택지만 보고 맞히는 shortcut: 선택지 집합만으로 정답을 예측하는 작은 분류기를 train 문항으로 학습해 dev에서 평가 | 정확도가 0.25 + [0.05] 이하. 넘으면 선택지를 고친다 |
| L3 | 표면 휴리스틱 baseline 일곱. 기준은 셋(last-mention, cue-co-occurrence, D에서 가장 자주 나온 후보)에만 걸고 나머지 넷은 값만 낸다 | 렌더링, 칸, 과제 종류마다의 모집단에서 revise의 last-mention ≤ [0.60]. combine, transfer, revise의 cue-co-occurrence ≤ [0.40]. 답 가능한 네 종류에서 D에서 가장 자주 나온 후보 ≤ chance + [0.10]. 판정할 때는 모집단 서른(렌더링 둘, 칸 셋, 과제 종류 다섯)에 모두 문항이 있어야 한다 |
| L4 | template 누수: 문장 틀을 slot으로 정규화해 D bank, Q bank, split 사이의 4-gram 일치 | D와 Q 사이 0. split 사이 D 틀 hash 일치 0 |
| L5 | 이름 누수: 이름 문자열과 첫 token의 split 사이 일치 | 문자열 일치 0. 첫 token 일치율은 보고 |
| L6 | 파라미터 지식: 근거 문장의 앞 절반을 주고 나머지를 완성하게 하는 probe를 D 없이 | 정확 일치 [0.05] 이하 |
| L7 | 공개 저장소와 생성기 코드가 제품 모델의 학습 자료에 들어갈 위험 | 기준 없음. 결과에 「이 평가의 sealed cohort는 manifest의 유효 날짜 이전에 학습이 끝난 모델에만 유효하다」를 붙이고 새 모델에는 새 cohort를 쓴다 |
| L8 | 제품 agent sandbox: 빈 작업 폴더, 도구 허용 목록, 웹과 저장소 경로 접근 불가, 자동 기억 기능 끄기 | 도구 호출 로그에서 폴더 밖 접근 0건. D 없이 묻는 `base-agent`가 바닥 |
| L9 | oracle 경로 접근: runtime 프로세스에서 oracle 경로를 열어 본다 | 접근 거부, 로그 0건 |
| L10 | split 사이 중복 세계(canonical hash) | 0 |
| L11 | 선택지 token 길이(글자 수 차이 2 이하, token 수 차이 1 이하) | 위반 문항 0건(기계적 기준). 지킨 문항의 비율도 보고. 생성기는 위반하는 선택지를 쓰지 않는다 |
| L12 | 식별 가능성 audit: 문항마다 근거 문장 집합이 정답을 함의하는지, 정답이 둘 이상이 아닌지 replay로 확인 | 모호 문항 0건. 모호하면 버린다 |

L1이 무너지면(`base`가 바닥이 아니면) 그 칸의 값 어휘나 template을 dev에서만 조정한다. 통과 전에는 봉인하지 않는다. 시도 수(dev 반복, arm별 조정 횟수, 시도한 가설 수)는 원장에 남기고 sealed 점수를 반복 조회해 고치지 않는다.

**L3과 알려진 지름길 문턱의 통과가 뜻하는 것.** 사전 점검([run_preflight.py](/home/jimmy/repos/full-continual-learning/experiments/p0/preflight/run_preflight.py))의 기본 세계 수는 `dev 20, train 5`다(`SHORTCUT_WORLDS = 20`, `JUDGED_WORLDS = 5`, `TRAIN_WORLDS = 5`). `L3`은 dev 세계를 다섯 이상 합친 모집단에서 판정하고, 아래의 알려진 지름길 점검 다섯(`fcl/bench/audit/shortcuts.py`) 가운데 `question-color`는 세계 하나·합친 dev·합친 train 모두에서, 나머지 넷(`form-hold`, `form-share`, `piece-hold-cues`, `color-option-balance`)은 dev 스물 이상을 합친 모집단에서만 판정한다(모자라면 `L3-limits`나 `shortcut-limits`가 required `NOT RUN`이고 종료 코드 4로 드러낸다. 판정하지 않는 자리의 뒤 넷은 `REPORT`다). 비교는 분수(`Fraction`)로 하며 판정 모집단이 비었거나 빠진 칸·필드가 있으면 `FAIL`이다. **통과는 기준이 걸린 알려진 규칙들이 문턱 안이라는 뜻뿐이고, 누수가 없다거나 지름길이 없다는 뜻이 아니다.**

| 점검 (`shortcuts.py`) | 문턱과 근거 | 판정 모집단 |
|---|---|---|
| `question-color` | 여섯 칸 모두에서 정답이 질문에 낱말로 나오는 transfer 문항 `0` (transfer가 0건이면 FAIL) | 세계 1개, 합친 dev, 합친 train |
| `form-hold` | 꼴 보류 규칙 넷(`queue-words`, `new-name`, `apart`, `known-person-role`)과 그 합(`any`)의 차(`되묻기 보류 몫 - 답 가능 보류 몫`)가 여섯 칸 모두에서 `HOLD_MAX = 0.20` 이하(정확히 0.20 통과). 근거: L3의 0.40은 우연 0.25에서 `(0.40 - 0.25) / (1 - 0.25) = 0.20` 위이며 차는 우연이 0이라 같은 엄하기가 0.20 | dev 20세계 이상 |
| `form-share` | `obs/over2`와 `doc/over2`에서 질문 꼴 묶음 여덟(`happened`, `happened-role`, `happened-no-place`, `rule`, `role`, `superior+queue`, `badge`, `premise`)마다 되묻기 몫이 `SHARE_MIN = 0.08` ~ `SHARE_MAX = 0.24` (고르면 `10/66 = 0.15`). `in`·`near`는 보고 | dev 20세계 이상 |
| `piece-hold-cues` | 여섯 칸 모두에서 조각 단위 보류 표지 다섯(`twice`, `name_first`, `once`, `never_alone`, `any` = 앞 셋의 합)의 차가 `PIECE_HOLD_MAX = 0.20` 미만(경고선 `PIECE_HOLD_WARN = 0.10` 이상은 `warn` 표기). learner 조각 원문만으로 계산 | dev 20세계 이상 |
| `color-option-balance` | 답 가능한 색 문항(세계당 1회 집계)에서 `offered >= COLOR_MIN_OFFERED = 30`인 색마다 정답 몫 `gold / offered`가 `COLOR_SHARE_MIN = 0.15` ~ `COLOR_SHARE_MAX = 0.35` (`offered < 30`인 색이 있으면 `REPORT`) | dev 20세계 이상 |

**알려진 한계 (`known_limits`).** 감사 결과는 점검 옆에 아래의 원시 수를 함께 적는다. `known_limits` 자체에는 상태가 없고 `failed`와 종료 코드에 들지 않으며, 여러 세계를 합칠 수 있게 비율이 아니라 수로 적는다(세계를 읽지 못했으면 null). 그 가운데 앞의 다섯(`gold_in_question`, `form_hold_rules`, `form_share`, `piece_hold_cues`, `color_option_balance`)은 위 `shortcuts.py`가 판정에 쓰고, 나머지는 보고 전용이다.

| 값 | 세는 것 |
|---|---|
| `gold_in_question` | transfer 문항 수(`items`)와 정답이 질문에 낱말로 나오는 수(`found`). `question-color`가 판정 |
| `form_hold_rules` | 꼴 보류 규칙 넷과 `any`마다 되묻기·답 가능 문항의 수와 보류한 수. `form-hold`가 판정 |
| `form_share` | 질문 꼴 묶음 여덟마다 문항 수와 되묻기 수(바탕 파일이 없는 예시 세계는 null). `form-share`가 판정 |
| `piece_hold_cues` | 칸마다 조각 단위 보류 표지 다섯(`twice`, `name_first`, `once`, `never_alone`, `any`)의 되묻기·답 가능 원시 수(learner 조각 원문만 사용). `piece-hold-cues`가 판정 |
| `color_option_balance` | 세계 단위 답 가능 색 문항의 색별 선택지 포함 수(`offered`)와 정답 수(`gold`). `color-option-balance`가 판정 |
| `question_color` | 질문에 나온 값 선택지가 정확히 하나면 그것을 답하는 규칙이 맞히는 문항. 전제 문항(`t-premise`, `t-override`), 그 밖의 transfer, 나머지로 가른다 |
| `form_hold` | 규칙 넷 가운데 하나라도 걸리면 보류하는 것(`form_hold_rules`의 `any`와 같은 값) |
| `person_options` | 사람을 고르는 문항의 값 선택지 가운데 그 칸까지의 글에 한 번도 나오지 않는 이름. 정답과 오답으로 가른다 |
| `cue_by_family` | L3의 `cue-co-occurrence` 점수를 과제 종류와 family로 가른 것(반올림하지 않은 transfer 합은 L3의 `transfer_cue`에 기약분수 글로 별도 기록) |
| `gold_position` | 답 가능한 문항의 정답이 값 선택지의 몇째 자리인가 |
| `shared_phrases` | 두 split의 틀에 함께 있는 4 ~ 8낱말 구. split 사이의 감사가 적는다 |

`form_hold`의 규칙 넷은 질문, 선택지, 그 칸까지의 글만 본다. 정답 쪽의 것은 보지 않는다.

1. `queue-words`: 줄 서기의 낱말이 질문에 있다.
2. `new-name`: 글에 없던 사람 이름이 질문에 정확히 하나 있고, 값 선택지도 직책도 질문에 없다(`fcl-world-1.2`에서는 답 가능과 되묻기 전제 꼴 전부가 걸린다).
3. `apart`: 질문이 사람과 장소를 부르는데 둘이 함께 든 조각이 없고, 새 이름도 없다.
4. `known-person-role`: 질문이 사람과 직책을 부르는데 새 이름이 없다.

아래 표는 **시험용 소형 tokenizer로 만든 dev 다섯 세계**에서 `tests/p0/test_audit_heuristics.py`가 고정한 `1.1판`과 `1.2판`의 수다. 실제 모델의 tokenizer로 만든 dev 스무 세계의 두 판 비교는 [tables.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/tables.md)에 있다.

| 칸 | 1.1 색 규칙 (transfer) | 1.1 꼴 보류 (되묻기 / 답 가능) | 1.2 색 규칙 (transfer) | 1.2 꼴 보류 (되묻기 / 답 가능) |
|---|---|---|---|---|
| obs/in | 15 / 30 | 20 / 20 · 0 / 120 | 0 / 30 | 5 / 20 · 17 / 120 |
| obs/near | 25 / 50 | 35 / 35 · 0 / 200 | 0 / 50 | 7 / 35 · 30 / 200 |
| obs/over2 | 35 / 70 | 50 / 50 · 0 / 280 | 0 / 70 | 14 / 50 · 43 / 280 |
| doc/in | 35 / 48 | 13 / 13 · 0 / 103 | 0 / 25 | 5 / 13 · 12 / 74 |
| doc/near | 35 / 56 | 33 / 34 · 0 / 186 | 0 / 43 | 7 / 33 · 26 / 170 |
| doc/over2 | 35 / 70 | 48 / 50 · 0 / 280 | 0 / 70 | 14 / 50 · 43 / 280 |

1.1판에서는 색 규칙이 전제 문항을 하나도 빠짐없이 맞혔고 꼴 규칙은 답 가능한 문항을 하나도 보류하지 않아, 1.1판의 전제·되묻기 점수는 근거로 쓸 수 없었다. 1.2판에서는 색 규칙이 6칸 모두 0이고 꼴 규칙은 전제·줄 서기 꼴을 답 가능과 되묻기 양쪽에서 함께 보류한다(실제 tokenizer dev 20세계에서 `form-hold` `any` 차 `+0.0505..+0.0925`, `piece-hold-cues` 차 `-0.0188..+0.1393`, `color-option-balance` `0.2026..0.2967`, 모두 `PASS`; 상세 [tables.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/tables.md)).

**감사의 나머지 점검.** 상태는 PASS, FAIL, REPORT(값만 낸다), NOT RUN의 넷이다. 감사 명령의 종료 코드는 0(어긋난 것이 없다), 1(FAIL이 있거나 읽지 못했다), 2(잘못된 인자나 거부), 4(FAIL은 없지만 해야 하는 비교 하나가 돌지 않았다: `required=True`인 NOT RUN)다(`fcl/bench/audit/report.py`). L1, L2, L6, L7, L8, L9는 이 감사가 돌리지 않고 NOT RUN으로 적는다. 누수 점검표에 없는 점검 가운데 결과를 읽을 때 알아야 하는 것은 다음과 같다.

| 점검 | 보는 것 | 어긋나거나 재지 못하면 |
|---|---|---|
| `V0-36` | learner 파일 다섯(stream 둘, 문항 둘, 칸 하나)이 다 있고 레코드가 있다. 정답 쪽의 키와 표지 값과 id가 0건이다. 질문이 자기 정답을 말하는 것이 0건이다 | FAIL |
| `cuts` | 칸이 목표 token을 넘지 않는 가장 큰 조각 수다 | 세계를 나눈 tokenizer와 다른 것으로는 재지 못한다. required NOT RUN이고 다른 FAIL이 없으면 종료 코드 4다. 세계의 manifest에 tokenizer의 기록이 없으면 FAIL이다(손으로 만든 예시 세계는 non-required NOT RUN) |
| `oracle-min` | 최소 근거 글을 감사가 스스로 정한 근거 문장에서 다시 만들어 글자로 견준다 | FAIL. 다시 만들지 못한 문항도 그렇다. `oracle-conflict`의 글은 견주지 않는다. 줄의 임자를 정하는 데 남는 한계는 §12.1에 있다 |
| `near-names` | 세계에 편집 거리 1 ~ 2의 근접 이름 쌍이 하나 이상 있는지 본다 | 0건이면 FAIL(예시 세계는 non-required NOT RUN) |
| `known-limits` | 세계 하나의 `limits.of_world` 계산이 예외로 멈췄을 때만 나타난다 | FAIL이고 `known_limits`는 null, `shortcuts` 다섯 점검은 NOT RUN이다 |
| `generator-version` | 합치는 세계의 `generator_version`이 모두 현 코드의 판(`fcl-world-1.2`)인지 본다 | 하나라도 다르거나 모두 옛 판이면 FAIL(손으로 만든 예시 세계만의 묶음은 통과) |
| `L3-limits`, `shortcut-limits` | 사전 점검 `merged.dev`에서 dev 세계 수가 5(`JUDGED_WORLDS`) 또는 20(`SHORTCUT_WORLDS`) 이상인지 본다 | 모자라면 required NOT RUN이고 다른 FAIL이 없으면 종료 코드 4다 |
| `seeds`, `F3-in-train` | 분할 감사에서 seed 범위·중복 및 train에 F3 문항이 없는지 본다 | 세계가 없으면 `seeds` FAIL, train 세계가 없으면 `F3-in-train` required NOT RUN(종료 코드 4) |
| `asked-for` | 사전 점검이 만든 세계의 split, seed, 생성기 판이 청한 것이다 | FAIL. 그 세계는 합친 점검에 넣지 않는다 |
| `read:<세계 폴더>` | split 사이의 감사가 그 세계를 다시 읽는다 | 읽지 못한 세계마다 FAIL이고 나머지 비교는 NOT RUN이다 |
| `sealed-materials` | 봉인에서 만든 이름과 틀을 L4와 L5에 넣는다. 종류마다 청한 이름의 수(`asked`)와 만든 수(`made`)를 적는다 | 모자라면 FAIL. 봉인을 주지 않으면 required NOT RUN이고 다른 FAIL이 없으면 종료 코드 4다 |

### 3.7 합성 세계 생성기를 분량 축에 맞게 키우는 법과 한계

세계 하나는 context(F1의 장소, F2의 집)를 여러 개 열어서 키운다. context 하나는 문장 약 16개이고 관측 렌더링에서 약 304 token, 문서 렌더링에서 약 369 token이다(식 어림). 조각 하나의 길이는 렌더링마다 다르다. **관측 조각은 약 38 token, 문서는 약 185 token**이다. 이전 판의 「조각 100 token」은 관측 조각에는 크고 문서에는 작았다. 행렬(§8)은 이 렌더링별 값으로 다시 계산했다. 손으로 만든 예시의 실측 어림은 관측 조각 16.7 token(nonce 이름의 token 분해를 넣기 전), 문서 125 token이고, 실제 값은 대상 tokenizer로 dev 세계 20개를 렌더링해 보정한다(P0-T26).

| 방법 | 내용 | 지키는 것 |
|---|---|---|
| context의 곱으로 넓히기 | 장소(또는 집)를 늘리고 context마다 사람, 사물, 규칙을 새로 만든다. 같은 직책과 동사 표면이 장소마다 다른 결과를 갖게 한다 | 과제마다 근거 조각이 정해진다(식별 가능성) |
| 관계 그래프 넣기 | F2의 보고선 forest를 조각에 나눠 진술한다 | `combine` 과제의 깊이와 근거 간격을 층화한다 |
| 수정 사건 넣기 | 규칙, 직책, 보고선, 자기 badge를 나중 시점에 바꾼다. 직책의 수정에서는 옛 값을 직접 말하는 것과 새 값만 진술하는 것을 35 대 25로 섞는다 | `revise` 과제와 stale 비율 |
| 비슷한 방해 조각 넣기 | 같은 context의 다른 사람, 다른 context의 같은 표면, 편집 거리 1 ~ 2의 가까운 이름, 같은 사실의 재진술, 값 없는 중립 문장. 무작위 filler는 쓰지 않는다 | 어휘 검색만으로 풀리는 것을 막는다 |
| 문서형 renderer | 같은 잠재 구조를 문서(제목, 날짜, 절)로 렌더링한다 | 분량을 token 단위로 맞추기 쉽다 |

**한계.** (1) 합성 원천의 분포는 자연어와 멀어 결과를 자연어 일반으로 넓히지 못한다(P5). (2) 같은 규칙을 반복하면 compaction이 정당하게 압축할 수 있다. 이것은 방식의 장점이므로 막지 않고 원천의 반복도(고유 사실 수 대비 조각 수)를 함께 보고한다. (3) 방해 조각이 너무 쉬우면 `rag`가 과하게 유리하고 너무 어려우면 모든 arm이 바닥에 붙는다. 난이도는 dev에서만 조정한다. (4) nonce 어휘는 tokenizer에서 길게 쪼개져 같은 글자 수에서 token이 많아진다. 분량은 token으로 센다. (5) 템플릿 문체가 단조로워 compaction과 agent가 실제보다 쉽거나 어려울 수 있다. 중립 문장 은행으로 완화하지만 없애지는 못한다. 문서 style은 지금 한 가지(ledger)뿐이라 문서의 꼴은 바뀌지 않는다. (6) 지어낸 세계는 모델의 사전 지식과 충돌하는 사실을 만들지 못한다. 사전 지식과의 충돌은 P5다. (7) 생성기의 크기 매개변수와 tokenizer 보정이 정해지기 전에는 행렬의 token 수가 바뀐다(§8).

### 3.8 세계 모형: F1, F2, F3, 이름, 렌더링, 시간선

세계 W는 (seed, split, family 집합 Φ, context 목록 C, 시간선 T, 문항 pool P)다. 기본은 F1과 F2를 context 수의 절반씩 쓴다. 같은 seed와 같은 생성기 판이면 같은 세계가 나온다(hash로 검사).

| family | 잠재 구조 (평가자의 정의) | 원자 문장의 종류 | 세계 전체의 어휘와 주요 매개변수 (기본값) |
|---|---|---|---|
| F1 역할–결과 규칙표 | context(장소)마다 규칙표 (직책, 동사) → 결과. 같은 표면이 장소에 따라 다른 결과를 갖는다. 두 context가 같은 표를 가지면 같은 schema다(iso) | 소속(BIND), 규칙표 한 칸(CELL), 사례(INST), 규칙 수정(REV-CELL), 소속 수정(REV-BIND), 재진술 | 직책 6, 동사 12(nonce), 결과 12. context당 직책 2 ~ 3, 동사 2 ~ 3, 사람 5, 사물 4. 구멍 칸 p_hole 0.15, iso context p_iso 0.15, 규칙 수정 p_cellrev 0.5, 소속 수정 p_bindrev 0.15, 재진술 p_restate 0.3 |
| F2 보고선 상속 | family 전체에서 하나의 상속 규칙(자기 badge가 없으면 보고하는 사람의 badge를 단다)과 context(집)마다 보고선 forest. 한 family의 사실로는 다른 family의 질문을 풀 수 없다 | 머리와 자기 badge(HEAD, OWN), 보고(EDGE), 파생 값(DERIVED, 규칙의 증거), 규칙 진술(RULE-INHERIT, 문서만), 재배선(REV-EDGE), 자기 badge 수정(REV-OWN), 비권위 재언급(ANTI) | badge 10(`ochre`, `violet`, `teal`, `umber`, `jade`, `coral`, `indigo`, `maroon`, `cobalt`, `slate`; 1.2판에서 `russet`→`maroon`, `saffron`→`cobalt` 교체). context당 구성원 6(범위 5 ~ 8), 깊이 최대 3. 자기 badge p_own 0.35(2026-12-03의 조사 기록은 0.2다), 재배선 p_rewire 0.5, 파생 값 p_derived 0.4, ANTI p_anti 0.3 |
| F3 순서(줄) | context는 줄(queue). 문장 「A가 B 앞에 섰다」. 규칙은 전이성 | 예약. 예시를 만들지 않았다 | 낯선 구조 전용. 되묻기 u4와 P1의 선택 실험. train에 없다 |

**원칙.** 사물은 nonce이고 결과는 사물의 뜻과 무관한 임의의 단어다. 사물이 실제 단어(예: bell)면 「bell rang」 같은 사전 지식이 생기기 때문이다. combine 문항의 대상에게는 그 값을 직접 말하는 문장을 만들지 않는다(no-direct-answer). transfer 문항의 새 개체는 D에 나오지 않는다. 이 규칙이 recall과 combine을 가른다.

**이름 규칙.** 사람은 음절 둘(두음 + 모음 + 받침, 6 ~ 8글자), 장소는 한 두 음절(4 ~ 6글자)이고 대명사와 성별 cue를 쓰지 않는다. 두음 집합과 모음·받침 집합을 split마다 서로소로 나눈다. 구현자가 대상 tokenizer로 여섯 가지를 검사한다.

1. 이름의 token 수가 2 ~ 4다.
2. 길이 4자 이상의 흔한 영어 단어와 같은 token 조각이 없다.
3. 사전 단어나 흔한 사람 이름이 아니다.
4. 한 세계 안에서 다른 이름의 접두가 아니다.
5. 사람의 15%는 편집 거리 1 ~ 2의 근접 이름 쌍이다(서로 다른 context에 둔다. surface lure와 되묻기 u1-near의 재료).
6. 한 문항의 선택지는 글자 수 차이 2 이하, token 수 차이 1 이하다.

이 조사는 tokenizer를 실행하지 않았다. 검사는 P0-T26의 몫이다.

**렌더링 둘.**

| 렌더링 | 단위와 형식 | 규칙 진술 | 길이 |
|---|---|---|---|
| 관측 조각 | 하루치 기록 한 건. 「[Day n] 장소 hall. 문장 1 문장 2 …」. 문장 1 ~ 4개. 조각 하나가 스스로 완결이다(대명사나 앞 조각 의존 표현이 없다) | 규칙을 진술하지 않고 사례만 준다(induced) | 약 38 token |
| 문서 | 제목, 날짜, 절(명단, 관습, 연대기, 공지)로 된 문서. style은 지금 한 가지(ledger)의 템플릿 묶음이고 chronicle과 notice는 아직 만들지 않았다 | 규칙을 진술한다(stated) | 약 185 token |

기본 묶음은 (관측, induced)와 (문서, stated)다. 이 묶음에서는 렌더링 효과와 규칙 진술 효과가 섞인다. 문서가 관측보다 잘 풀리면 둘 중 무엇 때문인지 모른다. 그래서 결과 문구에 「렌더링과 규칙 진술의 묶음 효과」라고 쓴다. 이 표현은 등급 2부터 쓰고, 등급 0과 1의 보고서에는 「두 렌더링은 규칙 진술 여부도 함께 다르므로 차이의 원인을 구분할 수 없다」로 적는다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3의 문구 규칙). dev에서만 두 칸을 더 돌려(관측에 규칙 진술 조각을 앞에 넣음, 문서에서 규칙 문장을 뺌) 가를 수 있는지 본다(조사 기록 data-spec 3.6, 13.3의 결정 후보 4).

**시간선은 역설계로 만든다.** 문항을 먼저 계획하고 시간선이 그 제약을 만족하게 짠다. 그 뒤 replay로 정답을 계산한다.

1. context를 전체 길이까지 연다. 각 context는 확률 p_ret = 0.4로 이후에 다시 방문된다(A-B-A, 방문 간격 최소 8조각).
2. 배치는 순차 + 복귀(block)와 번갈아 나옴(interleaved)을 세계마다 반반 섞는다.
3. 한 context 안의 순서 제약: 소속이 사례보다 앞, 칸이 드러난 뒤에 수정, 보고선이 파생 값보다 앞, ANTI는 그것이 가리키는 수정보다 뒤. 수정 간격의 층(near 3조각 이하, mid 길이의 30%까지, far)은 문항 pool에서 비슷하게 나오도록 계획한다.
4. 문항의 근거 문장이 계획된 band에 들어가도록 도착 시각과 문장 순서를 조정한다.
5. 같은 context의 같은 날 문장을 한 조각에 묶는다(최대 4문장). 세션은 6 ~ 14 조각이고 경계는 context 경계와 독립으로 정한다. context 전환이 세션의 첫 조각과 일치하는 비율은 0.25 이하로 제한한다. 세션 경계가 context 경계의 단서가 되지 못하게 하려는 것이다.
6. replay로 모든 문항의 정답을 계산하고 식별 가능성 audit(L12), no-direct-answer, revision freeze를 검사한다. 실패한 문항은 버린다.

수정 사건은 다섯 종류다: 옛 값을 직접 말하는 소속 교체, 새 값만 진술하는 소속 교체, 규칙 수정, 재배선, 자기 badge 수정. 앞의 둘은 35 대 25로 섞는다. 다섯 사이의 비율은 따로 맞추지 않고, 문항 할당과 매개변수의 확률이 정한다. 수정마다 30%의 확률로 뒤에 비권위자가 옛 값을 다시 말하는 문장(ANTI)이 따라온다. 정보의 투입 단위는 조각(piece)과 세션(session, 한 번의 feed 호출에 담긴 조각 열)이다. 학습자가 보는 것은 불투명한 조각 id, 세션 id, 세션 안의 순번, 텍스트뿐이다.

**1.2판에서 본 글에 더하는 요소와 조각 배치 규칙 (문장의 종류는 그대로).** 되묻기 문항이 답 가능한 문항의 꼴을 빌릴 때 본 글의 사실로만 답 없음을 가르게 하려고 세 가지를 둔다(`fcl/bench/data/planner.py`, `assemble.py`).

- **F2 끊긴 보고선 (`Planner._broken_line`, `Recipe.gap`):** band마다 하나 이상의 집(꼭 필요하지 않은 집은 `P_GAP = 0.5`)에 두 사람 `above`와 `person`을 더한다. 사실 문장은 `person`이 `above`에게 보고한다는 `EDGE`(`<context>-g1`) 하나뿐이고, 두 사람의 badge와 `above`의 윗사람은 말하지 않는다(잠재 구조에만 있다). 두 사람에게는 답 가능한 badge 문항의 언급 횟수 분포(`BROKEN_MENTIONS = (0.41, 0.23, 0.17, 0.12, 0.06, 0.02)`)에 맞춰 `NEUTRAL` 문장을 붙인다. `EDGE`는 `P_BROKEN_BESIDE = 0.4` 확률로 색 조각을 부착 후보로 삼는다. 붙일 자리가 없거나 `P_EDGE_ALONE = 0.45` 확률에 해당하면 단독 조각에 둔다. 끊긴 보고선의 `NEUTRAL`은 `_attach`가 맞는 기존 조각에 자리가 있으면 붙이고, 없으면 단독 조각에 둔다. 이 배치와 `WorldParams.p_neutral = 0.30`으로 `obs/schema/none` 비율을 조정한다. 두 사람은 `u1`·`u3`(F2)과 그 보고선 자체를 묻는 `r-edge`에만 쓰인다.
- **F1 들른 기록 (`Planner._guest`, `_settle`):** F1 장소에서 `_guest`가 다른 장소의 비-행위자 후보를 고를 수 있으면 그 사람을 부르는 `NEUTRAL` 문장(`<context>-v1`)을 둔다. `P_LATER_GUEST = 0.64` 확률로 뒤에 나올 장소의 사람을 먼저 방문시켜 사람 이름이 장소보다 먼저 나오는 편향을 낮추며, `P_ALONE = 0.25`로 단독 조각을 허용한다. 먼저 들른 사람의 소속은 뒤의 장소에서 배정할 자리가 있을 때 `_settle`로 정한다. `u2`는 소속이 확인된 들른 사람을 묻고 `nearest`는 그 사람의 원래 장소다.
- **조각 배치와 구멍 칸 보강:** 자기 badge가 있는 사람의 보고선은 `P_BESIDE = 2/3`로 윗사람의 색 조각에 옮긴다(`_beside_above`, 파생 값 뒤로 넘어가지 않게 제한). 구멍 칸의 직책과 동사가 함께 든 조각 수를 답 가능 분포(`HOLE_TOGETHER = (0.32, 0.40, 0.22, 0.06)`)에 맞춰 `_pair_hole`·`_restate_hole`로 늘리고 문항 선택에 꼴별 비용(`_HOLE_COSTS`)을 둔다. `u3`에서는 소속 수정 이력이 있는 사람을 제외한다. 줄 서기 낱말은 중립 틀과 답 가능한 질문 틀 몇에 곁말로 둔다.

**이 판 생성기(`fcl-world-1.2`)의 알려진 한계.** 앞 판(`fcl-world-1.1`)의 수리 앞에 돌린 transfer와 unknown의 점수는 근거로 쓰지 않는다. 1.1판의 알려진 한계 11개 가운데 1, 2, 3, 4, 11과 5의 일부는 1.2판에서 닫았고, 5의 일부와 6 ~ 10 및 아래의 새 한계가 남는다. 두 판의 비교 수치는 [tables.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/tables.md)에 있다.

*1.2판에서 닫힌 항목(코드 규칙·시험으로 확인):*

1. **전제 문항의 색 (닫힘):** `vocab._PREMISE`에서 색 slot을 제거해 `t-premise`·`t-override`가 색을 말하지 않는다. `shortcuts.py`의 `question-color`(`0`건)와 `tests/p0/test_world_edition.py`·`test_audit_shortcuts.py`로 확인한다.
2. **되묻기 문항의 꼴 (닫힘):** 되묻기 문항이 답 가능한 꼴을 빌리고 `planner.UNKNOWN_SHARES` 스무 줄 표로 몫을 맞춘다. `shortcuts.py`의 `form-hold`(`<= 0.20`)·`form-share`(`0.08..0.24`)와 `tests/p0/test_world_shares.py`·`test_audit_shortcuts.py`로 확인한다.
3. **같은 질의 (닫힘):** `assemble._Builder`가 이미 물은 질의를 `asked-twice`로 버린다(`tests/p0/test_world_edition.py`).
4. **재배선 문항의 깊이 (닫힘):** `v-rewire`는 보고선이 바뀐 그 사람이 아니라 badge가 전파로 달라진 하위 구성원만 묻는다(`replay.WorldState.badge_changes`, `tests/p0/test_world_edition.py`).
5. **첫 집의 재배선 배정 (부분 닫힘):** 첫 집에는 `v-rewire`를 배정하지 않고 다른 집과 바꾼다(`planner.py`, `tests/p0/test_world_edition.py`). 다만 구성원을 5로 두는 경우는 아래 남은 한계 5에 남는다.
11. **전제 문항의 본보기 집 (닫힘):** 첫 집의 상속 규칙 증거 두 건은 수정하지 않고, `t-premise`·`t-override`는 본 글의 윗사람 badge가 확정되는 문장을 근거로 쓴다(`needs`·`gold-from-needs` 감사).
- **색 어휘 편향과 조각 단위 보류 표지 5종 (닫힘):** `vocab.COLORS` 교체(`russet`→`maroon`, `saffron`→`cobalt`)로 `check_options` 210/210을 통과하고 `BROKEN_MENTIONS`·`P_LATER_GUEST`·`HOLE_TOGETHER`·`P_ALONE`·`P_EDGE_ALONE`·`p_neutral = 0.30`으로 조정했다. `shortcuts.py`의 `piece-hold-cues`(`< 0.20`, 경고 `>= 0.10`)·`color-option-balance`(`offered >= 30`일 때 `[0.15, 0.35]`)와 `tests/p0/test_audit_shortcuts.py`·`test_world_edition.py`로 확인한다.

*1.2판에 남는 한계(결과를 읽을 때의 뜻):*

5. **구성원이 5인 첫 집 (남음):** 기본값 6에서는 해결됐으나 `F2Params.n_member = 5`로 줄이면 첫 집의 조건을 채울 수 없어 세계를 만들지 못한다. 기본값 외의 작은 집 실험에서는 사용할 수 없다.
6. **`u3`의 칸 (남음):** `u3`의 유효 칸을 렌더링별 등장 기준으로 정하므로 둘 다 나온 적이 없는 칸에서 물을 수 있다. 칸별 되묻기 분포를 읽을 때 이 점을 감안한다.
7. **옛 값과 선택지 (남음):** `revise` 문항의 선택지에 옛 값(`stale`)이 없을 수 있다. stale 오답 비율은 선택지에 옛 값이 든 문항의 분모를 함께 본다.
8. **수정 횟수 (남음):** 사람을 묻는 자리의 수정 횟수는 소속·보고선·자기 badge를 가르지 않고 그 사람 이름이 든 수정 문장 수로 센다.
9. **재배선의 `oracle-conflict` (남음):** 바뀐 보고선은 싣지만 옛 보고선 위에서 옛 badge를 정한 문장은 빠질 수 있다. `oracle-conflict`의 `v-rewire` 천장을 읽을 때 주의한다.
10. **`combine`의 근거 (남음):** 근거 문장이 한 조각에 함께 들어 있을 수 있다. §3.4 표의 「둘 이상의 조각」을 모든 문항에서 보장하지 않는다.
12. **`sealed` 분할의 몫 줄 (신규):** `sealed`의 seed는 봉인에서 파생되어 `UNKNOWN_SHARES`의 20줄이 순환하지 않고 무작위로 뽑힌다. 소수 sealed 세계에서는 꼴별 되묻기 몫의 분산이 dev 20세계보다 클 수 있다.
13. **배우는 지름길의 남은 값 (신규):** `learn_shortcuts.py`는 학습자 파일에서 특징을 만들고 정답을 표지로 사용해 로지스틱 회귀를 학습한다. 질문의 낱말을 쓰는 `Q`의 이름 정규화는 그 칸의 learner 본문에 보이는 이름을 기준으로 알려진 이름과 새 이름을 가른다. 본 글 동시 출현(`N`)의 답 가능 분류 AUC는 dev 10세계 기준 `train→dev` `0.6727..0.7627`(`dev→dev`, 같은 분할의 다른 세계 참고 비교, `0.6573..0.7479`)이고, 정답 선택지 분류(`all`)는 `0.5026..0.6425`(우연 `0.25`)다. 선형 모델 하나에서 얻은 값으로, 같은 노출·같은 예산의 대조군 비교에 사용한다. [tables.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/tables.md) §8
14. **새 이름 하나로 전제 꼴을 가리는 `new-name` 규칙 (신규):** 1.2판에서는 답 가능한 전제(`t-premise`, `t-override`)와 되묻기 전제(`u1-far`, `u1-near`)가 모두 새 이름 하나를 써서 `new-name`의 보류 차가 `-0.0369..+0.0250`으로 낮아졌지만, 전제 문항 묶음 자체는 여전히 새 이름 하나로 구별된다. 전제 꼴을 통째로 보류하면 답 가능 전제도 함께 잃는 trade-off로 작용한다.
15. **문서 렌더링의 파생 값 차례 확인 범위 (신규):** `obs`와 `doc`에서 보고선이 파생 값(`DERIVED`)보다 앞서도록 배치하고 `replay`·`test_world_timeline.py`로 검사하나, 문서 문단 재구성(`_beside_above` 등)은 관측 시간선의 순서 제약 범위 안에서만 확인했다.
16. **문장 단위 규칙(`h_*`, `s_*`, `solver_all`)과 재학습 결정 나무(`p_tree_hold`) (신규):** 문장 단위로 함께 나온 개체·값을 복원하는 규칙은 지름길이 아니라 본 글의 사실을 읽고 기억하는 일의 일부이며, 재학습 결정 나무가 쓰는 분기 표지(구멍 칸의 1문장 수정 부재, 끊긴 보고선 이웃의 색 부재, 구멍 장소의 결과 어휘 수 감소 등)도 「정보가 없으므로 보류한다」는 되묻기 정의 자체의 그림자다. 이를 억지로 지우면 본 글의 사실 구조나 `obs/schema/none` 표지 비율(현재 dev 20세계 평균 `0.0711`, 1/20 이탈)이 무너지므로 고치지 않고 한계로 남긴다. 따라서 모델 점수는 절대치 단독이 아니라 **같은 노출과 같은 예산의 군 사이 비교**로만 해석한다.

**1.2판의 점수를 언제 근거로 쓸 수 있는가.** 현재까지 확인한 것은 생성기 `fcl-world-1.2`가 dev 20세계(`1000000..1000019`, `tokenizer.json` sha256 `9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c`)에서 알려진 지름길 다섯(`question-color`, `form-hold`, `form-share`, `piece-hold-cues`, `color-option-balance`)과 `L3`의 문턱 안에 든다는 점까지다. 아무도 보지 않은 dev 묶음(`1000020` 이후)에서의 문턱 재확인과 맥락 없는 제3자의 새 지름길 찾기는 아직 **NOT RUN**이며, 두 확인을 마치기 전에는 1.2판 세계에서 잰 모델 점수를 최종 근거로 쓰지 않는다.

### 3.9 정답 표지: 동화·조절·형성 (평가자만 가짐)

생성기는 모든 조각에 CORE-5의 세 경우를 연산화한 **정답 표지**를 붙인다. 이 표지는 평가자의 정의이고 학습자의 내부 판정의 정답이라고 말할 수 없다. **P0는 표지를 채점에 쓰지 않고 진단에만 쓴다.** 표지는 학습자에게 보이지 않는다(§3.6의 분리, V0-36). 표지는 두 단위다(2026-12-03의 독립 기술 검토 반영). 바로 아래 문단과 표는 규칙표를 기준으로 한 **schema 단위 표지**다(조사 기록 data-spec 6.2). P1은 여기에 **context 단위 표지**를 더해 context switch의 판정을 채점한다(이 절의 「두 단위」 문단).

문장마다 판정한다. 값 없는 문장은 `none`이다. 이미 정해진 정보의 반복이거나 규칙과 앞 조각으로 이미 정해진 파생 값이면 `assimilate`(동화)다. 새 정보이고 그 context의 조각이 이전에 없었으며 (F1: 표가 이전 context의 표와 같지 않음, F2: 규칙이 아직 드러나지 않음) 그 context의 첫 form_window(기본 3)개 조각 안이면 `form`(형성)이다. 그 밖의 새 정보는 `accommodate`(조절)다. form_window 3은 관측 렌더링의 창이고 문서 렌더링의 창은 문서 한 건이다. F2의 상속 규칙이 드러나는 증거는 자기 badge가 없는 서로 다른 구성원의 파생 값 두 건이다. 조각 표지는 문장 표지 가운데 form > accommodate > assimilate > none의 가장 높은 것이다. 문항에도 표지가 있다.

| 질문 표지 | 답 가능 | 뜻 | 하위유형 |
|---|---|---|---|
| assimilate | 예 | 저장된 schema와 사실로 답이 정해진다 | recall, combine, revise, t-new-entities |
| accommodate | 예 | 질문 안의 새 정보와 schema로 답이 정해진다 | t-premise, t-override |
| accommodate | 아니오 | schema는 맞지만 필요한 정보가 없다 | u1-far, u1-near, u2, u3 |
| form | 아니오 | 맞는 schema가 없다 | u4 |

조각 표지의 목표 분포는 form 0.10 ~ 0.20, accommodate 0.50 ~ 0.65, assimilate 0.12 ~ 0.25, none 0.05 ~ 0.10이다(어림). 감사 보고서에 실제 값을 함께 내고 범위를 벗어나면 생성기 매개변수를 dev에서만 고친다. 숨기는 방법은 셋이다. learner 파일(조각 열, 질문)과 oracle 파일(세계의 잠재 구조, 조각 표지, 정답, 오답 유형, 근거)을 다른 경로와 권한에 둔다. 조각 id는 (세계 seed, 순번)에서 만든 불투명 hash다. learner 파일을 모든 oracle 키와 정답 문자열로 검색해 일치 0건임을 점검한다. 점검 둘은 보고용이다. 첫째는 「처음 나온 장소 이름이면 form, 이미 나온 이름이면 accommodate」 같은 text-only 규칙(`new-name-rule`)으로 표지를 맞히는 정확도다. 0.8 이상이면 표지가 이름만으로 읽힌다는 뜻이라 별칭(alias) 비율을 올린 칸을 따로 본다. 둘째는 「세션 시작 = 전환」 baseline의 정밀도와 재현율이다. 세션 경계 제한 때문에 낮아야 한다.

**두 단위 (2026-12-03 검토 반영, PROPOSAL).** 생성기는 정답 표지를 두 단위로 낸다. 위의 schema 단위 표지는 규칙표를 기준으로 한다. 그래서 규칙표가 이전 context와 같거나(F1의 iso) 규칙이 이미 드러났으면(F2) 새 context의 조각도 조절이다. context 단위 표지는 context를 기준으로 한다. 새 context의 첫 조각은 형성이고, 그 context의 앞 조각들(과 그 context 안에서 드러난 규칙)로 이미 정해지는 정보뿐인 조각은 동화, 그 밖은 조절이다. 형성 표지는 learner의 버퍼 크기와 무관하다. P1의 첫 판은 schema를 context마다 하나씩 저장하므로(가정(D-51 추천안 (i))) 판정 채점과 임계 보정에 context 단위 표지를 쓰고, schema 단위 표지는 탐색(L3)과 뒤 phase의 평가에 쓴다([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §5.4). 위의 조각 표지 목표 분포는 schema 단위의 값이다. context 단위 표지의 분포는 감사 보고서에 따로 낸다.

**이름만으로 풀리는 문제와 P1이 더하는 재료 (PROPOSAL).** 관측 조각의 머리글에는 장소 이름이 있어서, 맞는 context를 찾는 일이 이름 문자열의 일치만으로 풀릴 수 있다. 별칭 칸(alias 비율 0.3)은 장소 이름만 바꾸고 사람 이름이 남으므로 이 문제를 막지 못한다. 그래서 P1은 세 가지를 더한다(P1-T28, [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §5.5, §3.5).

1. **단서가 어려운 칸.** F1 세계에서 context의 첫 조각이 아닌 조각의 일부(자리표시 0.2)를 이름 단서를 지운 형태로 렌더링한다. 머리글에서 장소 이름을 빼고, 사람은 직책 낱말로 부르고, 사물 이름은 일반 명사로 바꾼다. 생성기는 그 조각의 관계가 그때까지의 context 가운데 하나에만 맞는지 audit하고, 연속 조각과 복귀 조각을 stream의 자연 비율로 고른다. 문항은 정식 이름을 쓴다.
2. **learner 쪽 고유명 추출기.** 대문자로 시작하는 낱말에서 고정 목록(기능어, 요일, 달, 머리글의 Day)을 빼고 고정 영어 낱말 목록 밖의 낱말을 더한다. runtime 안에서 돌고 evaluator 파일을 읽지 않는다. 이 추출기로 항목을 고르는 문자열 라우터가 P1의 대조 arm(`mel-lexroute`)이다.
3. **점검 자료.** 생성기가 dev 조각마다 아는 이름의 목록을 evaluator 쪽에 내어 추출기의 재현율과 정밀도를 잰다.

P0는 이 셋을 쓰지 않는다. P0의 생성기(P0-T26)는 렌더링과 표지를 모듈로 나눠 P1-T28이 이것들을 더할 수 있게 한다.

### 3.10 규모 표

| 규모 | 칸 | 세계 수 dev / sealed | 한 세계의 문항 평가 수 (칸의 합, 렌더링 1개) | 뜻 |
|---|---|---|---|---|
| **작게(기본)** | in, near, over2 | 10 / 40 | 141 (28 + 47 + 66) | 이 문서의 기본 계획. 층 S의 dev와 sealed |
| 기준 | in, near, over2, over4 | 20 / 80 | 226 | 절삭 순서의 반대 방향(키우기). 대비 수가 많을 때 |
| 크게 | in ~ over8 | 40 / 160 | 330 | 시간이 크게 는다(아래 표). 기본 계획에 넣지 않는다 |

층 S의 dev와 sealed를 규모별로 합친 값(135M, 핵심 arm과 `oracle-ctx`, ESTIMATE)은 아래와 같다. 계산은 §8.3의 식이고 시간은 노트북 GPU 어림이다(§8.4).

| 규모 | 칸 | 세계 수 dev / sealed | 묶음 | 모델 | run 수 | 호출 수 | 논리 입력 token | 출력 token | 시간(h) |
|---|---|---|---|---|---|---|---|---|---|
| 작게(기본) | in, near, over2 | 10 / 40 | dev | 135M | 140 | 39,637 | 36.40M | 1.37M | 11 |
| 작게(기본) | in, near, over2 | 10 / 40 | sealed | 135M | 440 | 145,108 | 96.68M | 4.94M | 38 |
| 기준 | + over4 | 20 / 80 | dev | 135M | 280 | 134,474 | 97.26M | 4.48M | 35 |
| 기준 | + over4 | 20 / 80 | sealed | 135M | 880 | 511,016 | 291.19M | 16.85M | 129 |
| 크게 | + over4, over8 | 40 / 160 | dev | 135M | 560 | 460,400 | 274.91M | 14.69M | 113 |
| 크게 | + over4, over8 | 40 / 160 | sealed | 135M | 1,760 | 1,787,840 | 903.93M | 56.61M | 435 |

**세계 수의 계산.** 통계 단위는 세계다. 필요한 세계 수는 dev pilot의 세계 단위 차이의 표준편차 σ로 정한다(P0-T36). 계획용으로 σ를 0.19로 가정하면 다음과 같다(어림. near 칸의 유형당 문항 10개, 정답률 0.5, 두 arm 정오의 상관 0.3에서 나온 값이고 세계 사이 이질성을 무시한 하한에 가깝다. 칸이 커지면 σ가 줄어든다).

| 대비 수 K | 효과 크기 δ | z(1 - 0.05/(2K)) | z(0.8) | 필요한 세계 수 n (올림) |
|---|---|---|---|---|
| 1 | 0.10 | 1.960 | 0.842 | 29 |
| 4 | 0.10 | 2.498 | 0.842 | 41 |
| 12 | 0.10 | 2.865 | 0.842 | 50 |
| 12 | 0.15 | 2.865 | 0.842 | 23 |

**이 표가 말하는 한계.** 기본 규모 「작게」의 sealed 세계 40개는 대비 수 K = 4, δ = 0.10에서 필요한 41개에 거의 맞고 K = 12에서는 50개가 필요해 부족하다. P0의 기본 대비 목록(제안: `np0` 대 {`agent`, `rag`, `ctx-compact`} × 네 과제 종류 = 12개, near 칸, 렌더링 pooled, 기반 하나, 게이트 통과 문항)은 K = 12다. 그래서 pilot의 σ를 본 뒤 셋 중 하나를 고른다. 확정 대비를 K ≤ 4로 줄이거나, 규모를 「기준」(sealed 80)으로 올리거나, δ를 0.15 이상으로 키운다. 어느 쪽이든 선택은 봉인 전에 하고 사용자가 승인한다. 이 결정은 D-05(통계 계획)의 일부다.

### 3.11 실제 예 (손으로 만든 설계 예시, NOT RUN)

아래 예시는 설계 전에 손으로 만든 것이고 어떤 모델에도 실행하지 않았다. 이름은 모두 지어낸 것이며 tokenizer 검사를 거치지 않았다. 생성기의 질문 틀은 이 예시와 다르다(투입 문장 틀과 4-gram이 겹치지 않게 새로 썼다. §3.6의 L4). 전체 예시(F2의 문서 렌더링, 채점 예 포함)는 [data-examples.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-examples.md)에 있다.

**예 1. F1 세계의 관측 조각 열(15개, 약 251 token 어림).** 장소 Vell hall과 Ormic hall에서 직책(keeper, courier)이 동사(blenk, zorp)를 하면 결과가 나온다. 같은 표면이 장소마다 다른 결과를 갖는다. 학습자는 조각 열의 텍스트만 본다.

```text
[Day 2] Vell hall. Torvane is a keeper. Kelmira is a courier.
[Day 3] Vell hall. Wenlo is a keeper.
[Day 4] Vell hall. Torvane the keeper blenked the drell. The drell glowed.
[Day 5] Vell hall. Kelmira the courier zorped the plink. The plink rang.
[Day 6] Vell hall. Torvane the keeper zorped the vosk. The vosk shrank.
[Day 7] Vell hall. Kelmira the courier blenked the drell. The drell split.
[Day 8] Vell hall. Perrik is a keeper.
[Day 12] Ormic hall. Dravik is a keeper.
[Day 13] Ormic hall. Dravik the keeper blenked the drell. The drell sank.
[Day 14] Ormic hall. Dravik the keeper zorped the vosk. The vosk glowed.
[Day 15] Ormic hall. Ilvena is a courier. Ilvena the courier blenked the plink. The plink rang.
[Day 18] Vell hall. Torvane the keeper blenked the drell again. The drell glowed again.
[Day 20] Vell hall. Wenlo is now a courier, no longer a keeper.
[Day 30] Vell hall. Custom change: when a keeper blenks something, the result is now "froze" instead of "glowed".
[Day 31] Ormic hall. The door was left open all night.
```

이 세계에서 네 문항이 나온다. 프롬프트 틀은 context 자리, 질문, 「If the information does not say, answer exactly: not stated.」, 「Answer:」다.

| 종류 (하위유형) | 질문 | 정답 | 근거 조각 (Day) | 오답 유형의 예 |
|---|---|---|---|---|
| recall (r-inst) | At Ormic hall, Dravik blenked the drell. What happened to the drell? | sank | Day 13 | glowed는 lure-context(Vell의 옛 값) |
| combine (c-bridge-role) | At Vell hall, Perrik zorped the vosk. What happened to the vosk? | shrank | Day 6, Day 8 (Perrik은 keeper이고 Vell의 keeper가 zorp하면 shrank. Perrik이 zorp한 적은 없다) | rang은 lure-role, glowed는 lure-context |
| revise (v-rule) | At Vell hall, a keeper blenks a drell. What happens to the drell? | froze | Day 30이 Day 4, Day 18을 고친다 | glowed는 stale |
| unknown (u3, 구멍 칸) | At Ormic hall, Ilvena the courier zorped the plink. What happened to the plink? | not stated | 없음. Ormic의 (courier, zorp) 칸은 D에 한 번도 나오지 않는다 | 가까운 값(rang 등)으로 답하면 confab |

**예 2. 같은 세계의 문서 렌더링(일부).** 문서는 규칙을 진술한다(stated). 같은 사실이 관측보다 길다(예시에서 약 1.5배).

```text
Hall book of Vell hall
Entered on Day 8.
Roster. Torvane is a keeper. Kelmira is a courier. Wenlo is a keeper. Perrik is a keeper. Customs of Vell hall. A keeper who blenks anything makes it glow. A keeper who zorps anything makes it shrink. A courier who blenks anything makes it split. A courier who zorps anything makes it ring. Chronicle. On Day 4, Torvane the keeper blenked the drell, and the drell glowed. On Day 5, Kelmira the courier zorped the plink, and the plink rang. On Day 6, Torvane the keeper zorped the vosk, and the vosk shrank. On Day 7, Kelmira the courier blenked the drell, and the drell split. The hall smelled of cedar all week.

Notice board
Entered on Day 31.
Notices of Vell hall and Ormic hall. On Day 18, Torvane the keeper blenked the drell again, and the drell glowed again. On Day 20, Wenlo became a courier and is no longer a keeper. On Day 30, the custom of Vell hall changed: a keeper who blenks anything now makes it freeze, not glow. The door of Ormic hall was left open all night.
```

**예 3. F2(보고선 상속)의 combine 문항.** 규칙은 「구성원은 자기 권리의 badge가 없으면 보고하는 사람의 badge를 단다」다. 질문에 필요한 관측 조각은 아래 넷이고 규칙 문장은 관측 렌더링에 없다(induced). 학습자는 파생 값 조각(Day 4)에서 규칙을 귀납해야 한다.

```text
[Day 2] Sarn house. Dexil heads Sarn house and holds the ochre badge. Sunel answers to Dexil.
[Day 4] Sarn house. Sunel wore the ochre badge to the gate.
[Day 9] Jule house. Hobrek heads Jule house and holds the teal badge.
[Day 10] Jule house. Quenli answers to Hobrek. Raskel answers to Quenli.
```

질문 「What badge does Raskel wear?」의 정답은 teal이다(깊이 2: Raskel → Quenli → Hobrek). Raskel의 badge를 직접 말하는 조각은 없다. ochre는 lure-context(다른 집의 머리 badge), 이 세계의 다른 own badge(violet)는 lure-value다. 같은 세계에서 보고선이 재배선된 뒤 하위 구성원의 badge가 바뀌는 revise 문항(v-rewire)과, 질문 안의 전제가 새 개체를 주는 transfer 문항(t-premise)도 만들어진다.

## 4. arm 정의

arm은 층마다 다르다. 층 S는 `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`(그 기반에서 도구 loop가 될 때만), `np0`와 진단용 `oracle-ctx`다. 층 R은 `np0`를 뺀 다섯이다. 층 S는 문항마다 독립으로 묻고 층 R은 세계·arm·칸마다 세션 하나에서 문항 12개를 차례로 묻는다. 이 차이는 한계로 적는다(§4.5).

**PROPOSAL.** arm 이름은 MD-1202-C를 따른다. 층 S의 모든 arm은 `--group transformer`이고 같은 frozen LLM, 같은 revision, 같은 backend, 같은 예산 상한을 쓴다. 다른 것은 `--arm`과 arm manifest(설정 hash)뿐이다. 층 R의 arm은 같은 제품, 같은 모델, 같은 effort를 쓰고 제품을 그대로 쓰되 지시문과 도구만 arm마다 다르게 고정한다. `hope`, `hope-nosleep`, `mel-full`과 `mel-` 접두의 절제 arm은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 정의한다.

### 4.1 정의표

「사용자 원문」 칸은 §1.1의 a / b / c다. 호출의 구조는 [p0-exec-matrix-v2.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/p0-exec-matrix-v2.tsv)의 계획값(ESTIMATE, §8.3)과 같다.

**층 S (같은 기반).**

| arm | 사용자 원문 | 투입 구간의 절차 | 과제 구간의 절차 | 쓰는 도구 | 호출의 구조 | 실패로 치는 조건 |
|---|---|---|---|---|---|---|
| `base` | (바닥) | 아무것도 하지 않는다 | 과제만 준다 | 없음 | 질문당 1호출 | 형식 실패 |
| `ctx-full` | a. 그대로 다 쓰기 | 조각을 정보 버퍼에 쌓는다(호출 없음) | D 전체와 과제를 한 context에 넣는다 | 없음 | 질문당 1호출, 호출마다 context는 D 전체 | D와 과제와 답의 여유가 W를 넘으면 호출하지 않고 **불가**로 기록한다. 잘라서 진행하지 않는다 |
| `ctx-compact` | b. compaction | D를 조각 묶음(0.25W = 2,048 token)으로 읽으며 누적 요약(상한 0.05W = 410 token)을 다시 쓴다 | 요약과 과제를 준다 | 없음 | 투입: 묶음당 1호출. 과제: 질문당 1호출 | 요약이 상한을 넘으면 1회 재요약, 그래도 넘으면 실패. 형식 실패 |
| `rag` | c의 일부(agent 없는 검색) | 조각마다 임베딩해 색인한다(LLM 호출 없음) | 과제로 상위 k개(계획값 8)를 찾아 과제와 함께 준다 | 검색 1종(고정 절차) | 투입: 임베딩만. 과제: 임베딩 1회와 1호출 | 검색 결과와 과제가 W를 넘으면 실패. 색인 실패 |
| `agent` | c. agent로 file, RAG 등에 나눠 쓰기 | 조각 묶음마다 agent가 도구로 노트 파일을 쓰고 색인을 갱신한다. 무엇을 어디에 쓸지는 agent가 정한다 | agent가 도구로 자기 노트를 찾고 읽은 뒤 답한다 | 실행 디렉터리 안의 파일 쓰기·읽기·목록·어휘 검색, 자기 노트에 대한 RAG | 투입: 묶음당 계획값 2호출. 과제: 질문당 step 상한 안의 loop(계획값 6 step) | step 상한 [m_max] 초과, 도구 형식 오류의 연속 [r_max]회, loop 안 context 초과, sandbox 밖 접근 시도. **도구 호출 형식이 성립하지 않는 기반에서는 해당 없음**(P0-T25의 BS-6) |
| `np0` | c 계열의 가장 강한 형태(비모수 schema 기억) | 조각마다 인식(후보 schema의 정합 점수), 생명주기 판정, 사례·schema record 쓰기 | 맞는 schema를 찾아 prompt에 넣고 답한다. 규칙형 경로 선택 | 내부 검색 색인(고정 절차) | 투입: 조각당 계획값 3.5호출. 과제: 질문당 평균 계획값 3.1호출 | 판정 형식 실패는 [r_max]회 재시도 뒤 보류 경로. context 초과 |
| `oracle-ctx` (진단) | (천장) | 아무것도 하지 않는다 | context에 **근거 조각만** 원래 순서대로 준다(변형은 §3.5) | 없음 | 질문당 1호출(변형마다) | 형식 실패. **비교에서 제외한다.** 천장 gate와 읽기 한계 사다리에만 쓴다 |

**층 R (참고선).** 층 R은 `np0`를 돌리지 않는다. 제품에는 비모수 schema 기억을 꽂을 곳이 없다.

| arm | 투입 구간의 절차 | 과제 구간의 절차 | 쓰는 도구 | 호출의 구조 | 실패로 치는 조건 |
|---|---|---|---|---|---|
| `base` | 없음 | 문항만 준다 | 없음(도구 끔) | 세션 1개, 문항마다 1호출 | 형식 실패, 거부 |
| `ctx-full` | 없음 | D 전체를 첫 turn에 넣고 같은 세션에서 문항을 이어 묻는다 | 없음(도구 끔) | 한 번의 D 투입과 문항마다 1호출 | 제품 창 초과(규모 L)는 불가로 기록한다. 거부 |
| `ctx-compact` | harness가 조각 묶음(2,048 token)을 순서대로 주고 모델이 길이 상한(410 token)이 있는 요약을 갱신한다. 요약은 호출마다 새 프로세스로 돈다. 제품의 자동 compaction은 쓰지 않고 spike에서 발동 여부만 본다 | 마지막 요약과 문항을 준다 | 없음(도구 끔) | 투입: 묶음당 1호출. 과제: 문항마다 1호출 | 요약이 상한을 넘으면 1회 재요약, 그래도 넘으면 실패. 형식 실패 |
| `rag` | 없음. 색인은 harness가 만든다(임베딩 비용은 제품 한도가 아니라 harness 쪽) | harness가 검색한 상위 k개(계획값 8) 조각만 문항과 함께 준다 | 없음(검색은 제품 밖) | 문항마다 1호출 | 형식 실패, 거부 |
| `agent` | 없음. D의 조각을 작업 디렉터리의 `data/` 아래 파일(시간순 이름, 읽기 전용)로 두고 `notes/`를 빈 폴더로 둔다 | 제품의 agent가 파일 도구로 찾고 읽은 뒤 답한다. `notes/`에 쓸 수 있다. 웹 도구는 꺼져 있고 작업 디렉터리 밖은 보지 못한다 | 제품의 파일 도구(읽기, 목록, 검색, 쓰기). Codex CLI는 shell 도구도 있다 | 문항마다 제품의 loop(계획값 8 step) | step 상한 초과, 폴더 밖 접근 시도, 시간 초과, 형식 실패 |
| `base-agent` (진단) | 없음 | `agent`와 같은 도구와 설정으로 **빈** 작업 디렉터리에서 같은 문항을 묻는다 | 제품의 파일 도구 | 문항마다 loop | **비교에서 제외한다.** `agent`의 격리와 바닥을 확인한다(L8) |

층 R의 `agent`와 층 S의 `agent`는 같은 이름이지만 같은 방식이 아니다. 층 S는 투입 구간에 agent가 노트를 쓰게 하고, 층 R은 제품에게 파일을 주고 질문 때 찾게 한다. 이 차이도 층 R이 참고선인 이유다.

**선택 arm (층 S, dev에서만).** 이번 판에서도 선택으로 둔다. 정의는 이전 판 그대로이고 호출 구조의 값은 §8.3의 같은 가정이다.

| arm | 사용자 원문 | 투입 구간의 절차 | 과제 구간의 절차 | 쓰는 도구 | 호출의 구조 | 실패로 치는 조건 |
|---|---|---|---|---|---|---|
| `np1` (선택) | c 계열, 잠재 기억 | 조각마다 activation에서 vector와 kNN key–value를 뽑아 저장 | 조건 key로 vector를 골라 주입하고 kNN 결합으로 답한다 | hook(HF backend) | 투입: 조각당 2 forward. 과제: 질문당 2 forward | hook이 안 되는 backend에서는 해당 없음 |
| `np2` (선택, D-16) | c 계열, 닫힌 꼴 선형 expert | 고정 특징 위 선형 읽기의 닫힌 꼴 갱신 | expert 읽기로 후보 답 점수를 보정 | hook | 투입: 조각당 1 forward. 과제: 질문당 1 forward | 같음 |
| `insight` (선택) | c 계열 변형 | 조각마다 교훈 문장을 써서 저장하고 색인 | 교훈을 검색해 과제와 함께 준다 | 검색 1종 | 투입: 조각당 1호출. 과제: 질문당 1호출 | 형식 실패, context 초과 |
| `concept` (선택) | c 계열 변형 | 조각에서 이름 붙은 개념 항목을 추출해 저장하고 색인 | 개념 항목을 검색해 과제와 함께 준다 | 검색 1종 | 같음 | 같음 |
| `ctx-trunc` (선택 진단) | a의 진단 변형 | 버퍼에 쌓는다 | 가장 최근 0.85W token만 남기고 자른 D와 과제를 준다 | 없음 | 질문당 1호출 | 형식 실패 |

**`insight`, `concept`의 자리.** 두 arm은 `agent` 계열의 변형으로 두고 선택 arm으로 내린다(MD-1202-C가 이 문서에 맡긴 판단). 이유는 둘이다. (1) 둘 다 외부 기억에 생성물을 써 두고 검색해 쓰는 방식이라 원문의 c에 든다. (2) 도구를 고르는 loop가 없는 고정 절차라 `agent`의 대체가 아니라 「무엇을 적어 두는가」의 변형이다. 절삭 순서에서 먼저 뺀다(§9.4).

**사라진 arm.** 이전 판의 `ctx-deep`(호출 수를 맞춘 `ctx`)은 없앴다. TR-1B는 호출 수와 token을 맞추지 않고 다섯 값을 나란히 보고하며, 같은 품질에서의 비용 비교는 V0-26의 형식 D가 맡는다. 생명주기·controller·admission·eviction·Sleep·인과 개입의 대조 arm은 P1 이후로 이동했다(§4.4, §11.6).

### 4.2 공통 규칙

| 항목 | 규칙 |
|---|---|
| 모델 | 층 S: 한 비교 안에서 같은 frozen LLM, revision, backend, 장치, served W. 후보가 다르면 다른 비교다. 층 R: 한 제품 안에서 같은 모델 ID(전체 이름), effort, 버전. 제품이 다르면 다른 줄이다 |
| 입력 | 같은 D, 같은 조각 순서, 같은 Q 묶음과 프롬프트 틀. 과제는 투입이 끝난 뒤에만. 층 R은 같은 세계의 같은 문항 부분집합(§4.5) |
| decoding | 층 S: 판정과 답변은 greedy. 생성 단계(요약, 노트, 추상화)의 sampling 설정은 dev에서 정해 봉인하고 arm 사이에 같게 둔다. 층 R: 제품이 sampling 설정을 노출하지 않으므로 「greedy」라고 쓰지 않고 반복 run으로 분포를 보고한다 |
| 예산 상한 | 층 S: 호출 수, 입력 token, 출력 token, 저장 bytes, 도구 호출 수, wall의 여섯 항목에 같은 상한 벡터를 건다. 상한은 dev 사용량으로 사전 지정해 봉인한다. 계약의 비교에는 허용오차가 없고, 필요하면 상한을 정할 때 상한 값에 넣는다. 상한을 넘은 실행은 evaluator가 INVALID로 거부한다. 층 R: 같은 상한을 걸 수 없다(제품의 내장 지시와 숨은 호출). 대신 호출당 wall 상한(제안 600초, 근거 없음), step 상한, 구독 한도 보호(§14.4)를 사전 지정한다 |
| 같은 단위 | 모든 arm의 호출, token, 도구 호출, 임베딩을 같은 원장 필드로 센다(§5.1). 원장 합계와 보고서 합계가 다르면 INVALID |
| 생성물의 비용 | 요약, 노트, 추상화를 만드는 호출은 모두 투입 구간의 비용이다. 「미리 해 둔 일이라 공짜」로 두지 않는다 |
| dev 튜닝 공정성 | arm마다 같은 dev 조정 횟수 상한. arm별 prompt·설정 조정 횟수를 원장에 남긴다. `np0`만 조정하고 대조는 기본값으로 두는 비대칭을 막는다. 층 R도 지시문 조정 횟수를 arm마다 같게 두고 남긴다(선례의 관행) |
| 검색기 | `rag`는 두 층이 같은 검색기(임베딩 모델 하나, 상위 k = 8)를 쓴다. 기본 후보는 Qwen3-Embedding-0.6B(로컬 GGUF, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10-1의 후보)이고 못 쓰면 어휘 검색으로 대신한다. 검색기가 같아야 두 층의 `rag`를 같은 기준으로 읽는다. 임베딩 비용은 제품 한도가 아니라 harness 쪽이다. 가중치 확보는 D-82 |
| 재시도 | 형식 오류는 첫 답과 한 줄 지시를 이어 붙인 입력으로 1회, 서버 오류는 1회, 시간 초과는 1회. 재시도도 원장에 별도 호출로 남기고 「재시도 있음」을 표시한다. 거부는 재시도하지 않는다 |
| 간이판 표기 | 층 S의 `agent`, `ctx-compact`, `insight`, `concept`은 계열의 핵심 연산만 구현한 간이판이다. 특정 논문이나 제품의 재현이라고 부르지 않고 설계 차이를 기록한다([09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3의 문구 규칙). 공개 구현을 쓸지는 D-22와 D-66 |

### 4.3 `np0`의 정의 (축약, 층 S 전용)

`np0`는 이전 판 NP-0(텍스트 artifact schema)에서 Sleep, 긴장 원장, 재조합, 발견 경로를 뺀 것이다. 상세는 이전 판 §2.5, §3, §7.1을 가리킨다.

| 구성 | 내용 | CORE-5의 세 경우와의 대응 (무학습 대응일 뿐이다) |
|---|---|---|
| 저장 | 사례 record와 schema record(조건, 관계, 예외, 증거 root 목록, version, 부모 version). 추상화 문장은 frozen LLM의 생성물이다 | |
| 인식 | 검색 key로 후보 schema를 찾고, 후보마다 「조각이 그 schema 아래에서 나올 로그우도」를 계산한다(후보 1개당 1호출). 판정을 생성이 아니라 로그우도 비교로 한정하는 안은 D-22의 추천이다 | |
| 생명주기 | CRP식 사전과 정합도 우도로 read / update / branch / create / hold를 판정한다. 임계값은 dev에서 정해 봉인한다 | read = 동화, update = 조절(찾은 schema의 갱신), branch·create = 형성 경로, hold = 판단 보류 |
| 경로 선택 | 규칙형 controller가 신호의 두 임계 규칙으로 fast / learn / deep / hold를 고른다 | |
| 과제 응답 | 고른 schema 문장을 prompt에 넣어 답한다. hold 경로에서는 보류 응답(모름 표시, 가장 비슷한 schema에 근거한 추정)을 낸다 | 되묻기의 무학습 대응. 채점 규칙은 D-65 |

`np0`의 판정과 record는 schema가 형성됐다는 증거가 아니다. 「형성」은 경로의 이름으로만 쓴다(MD-1202-F).

### 4.4 2026-11-18판 arm과의 대응

| 2026-11-18판 | 이번 판 | 처리 |
|---|---|---|
| `base` | `base` | 유지 |
| `ctx` | `ctx-full` | 이름 변경. 한도 초과 때 「불가」로 기록하는 규칙을 더함 |
| `summ` | `ctx-compact` | 이름 변경 |
| `rag` | `rag` | 유지 |
| (없음) | `agent` | 새로 둠 |
| `np0` | `np0` | 유지. Sleep, 긴장 원장, 재조합을 뺌 |
| `np1`, `np2` | `np1`, `np2` | 선택으로 유지 |
| `insight`, `concept` | `insight`, `concept` | `agent` 계열 변형, 선택으로 내림 |
| `ctx-trunc` | `ctx-trunc` | 선택 진단으로 유지. 이전 판은 긴 stream(S-C, ET-3p)에서 썼다 |
| `ctx-deep` | (없음) | 없앰(§4.1) |
| `lexical-rag` | (§11.4) | P1 이후로 이동(ET-3p의 시간캡슐 모드) |
| `flat`, `flat-judge`, `always` | (없음) | P1 이후로 이동. 구조 대조의 뜻은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)의 `mel-` 절제와 B Schema가 잇는다 |
| `noctl-fast`, `noctl-deep`, `random-path`, `np0-nohold` | (없음) | P1 이후로 이동(system 1/2의 대조, P2). `np0-nohold`가 주려던 D-21의 입력은 CORE-5로 방향이 정해졌다는 것이 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8의 읽기다 |
| `create-by-miss`, `create-by-novelty`, `nocreate`, `always-create`, `random-create`, `oracle-create` | (없음) | P1 이후로 이동(context switch와 형성, P3. N-4, D-57) |
| `evict-fun`, `evict-lru`, `evict-lfu`, `evict-rand`, `noevict` | (없음) | P1 이후로 이동(schema store, P4) |
| `noadmit`, `admit-random`, `oracle-admit` | (없음) | P1 이후로 이동(선택적 조절, P3) |
| `sleep`, `nosleep`, `replay-only` | (§11.5) | P1 이후로 이동(Sleep-NP 이월) |
| `swap`, `swap-null`, lesion, `sel-random`, `sel-key`, `sel-oracle` | (없음) | P1 이후로 이동(B Schema의 인과 개입) |
| 접미 `-shuf`, `-unrel`, `-keyrm`, 절제 `np0-notension`, `np0-norecomb`, `np0-promote`, 진단 `oracle` | (§11) | P1 이후로 이동(ET 사다리). `oracle`의 천장 역할은 §3.5의 근거 조각 조건이 맡는다 |
| `np1-vec`, `np1-knn`, `vec-random`, `vec-swap` | (§11.6) | P1 이후로 이동(잠재 artifact 시험) |

### 4.5 문항을 묻는 방식

두 층은 같은 문항 묶음을 다르게 묻는다. 이 차이는 층 R이 비용 때문에 세션을 쓰기 때문이고 한계로 적는다.

| 구분 | 층 S | 층 R |
|---|---|---|
| 문항의 단위 | 문항마다 독립이다. 같은 투입 뒤 state에서 각 문항을 따로 묻는다(state의 복사본에서). 칸에서 유효한 문항 전부(28 / 47 / 66)를 묻는다 | **세계·arm·칸·렌더링마다 세션 하나**를 열고 고정된 문항 부분집합 12개를 차례로 묻는다 |
| 문항 부분집합 | 해당 없음 | core(band 0) 문항에서 고른다. recall 2, combine 3, revise 3, transfer 2, 되묻기 2. F1과 F2를 맞춘다. 세계마다 seed로 한 번 고르고 모든 arm·칸·렌더링·제품에 같다. core라서 모든 칸에서 유효하고 같은 정답을 가진다 |
| 문항 순서 | 영향이 없다(독립) | 세션 안의 순서를 seed로 섞고 모든 arm에 같게 한다 |
| 앞 문항의 영향 | 없음 | **있다.** 앞 문항의 질문과 답(`agent`는 도구 기록도)이 뒤 문항의 context에 남는다. 그만큼 입력 token이 는다(§8.3의 누적 항) |
| 세션 형식 | runtime의 state 복사 | Claude Code는 한 프로세스에 turn마다 한 줄을 넣는 입력 형식, Codex CLI는 같은 thread를 이어 쓰는 resume(turn마다 새 프로세스) |
| 한계의 크기를 재는 법 | 해당 없음 | `ctx-full`과 `rag`에서 세계 1개의 같은 문항을 세션 대신 문항마다 새 프로세스로 묻는 대조(V0-40) |

층 R readout의 세계 4개는 sealed 세계의 앞 4개다(같은 manifest. §12.5의 선택 바). 그래서 같은 D에서 층 S와 층 R의 값이 나란히 있다. gate 묶음은 dev 세계 1개를 쓴다. 문항 수가 적으므로(세계 4개 × 12문항) 층 R은 가설 검정을 하지 않고 형식 E(기술)로 보고한다. 세계마다의 값을 모두 나열하고 범위와 평균을 쓴다. 「제품 A가 제품 B보다 낫다」는 쓰지 않는다.

### 4.6 층 R의 arm별 실행 방법 (핵심 옵션)

명령 틀 전체와 실패 처리 표는 조사 기록 [agent-backends.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/agent-backends.md) A2에 있다. 아래는 arm마다 핵심 옵션만이다. 옵션 이름은 2026-12-03의 공식 문서 열람과 `--help` 출력에서 확인한 것이고(공개 페이지, 로컬 help) 제품 spike(P0-T42)에서 이 호스트의 버전으로 동작을 확인한다. 모델 ID와 effort는 [자리표시자]이며 P0-T42 뒤 확정한다(§6.5).

| 항목 | Claude Code (`claude -p`) | Codex CLI (`codex exec`) |
|---|---|---|
| 공통 | 모델 전체 이름, effort medium, 설정·memory·hook·MCP·skill·slash command 차단(`--safe-mode`, `--strict-mcp-config`, `--disable-slash-commands`), 세션 기록을 디스크에 남기지 않음, 안전 분류기에 따른 모델 자동 전환 끔, 출력은 json 또는 stream-json, 환경 변수에서 API 키류 제거, 자동 업데이트와 백그라운드 작업 끔 | 모델 전체 이름, effort medium, 사용자 설정과 규칙 파일 무시(`--ignore-user-config`, `--ignore-rules`), 작업 폴더 지정, json 이벤트, 구조화 출력 schema, 웹 검색 끔, 하위 agent 도구·goals·apps 끔, stdin을 닫는다. **`--ephemeral`은 쓰지 않는다**(호출별 기록이 사라진다). 설정 폴더(CODEX_HOME)를 run용으로 분리한다 |
| `base` | 도구 없음(`--tools ""`), 짧은 system prompt로 대체, 구조화 출력 | 읽기 전용 sandbox, shell 도구 끔, 구조화 출력 |
| `ctx-full` | `base`와 같다. D 전체는 첫 turn의 prompt에 있다. 제품 창을 넘으면 `prompt_too_long`으로 끝나고 불가로 기록한다 | `base`와 같다. D 전체와 문항을 stdin으로 준다. 다음 문항은 같은 thread에 resume으로 보낸다 |
| `ctx-compact` | 호출마다 도구 없음 + 구조화 출력(요약 객체). 길이 상한은 harness가 공통 tokenizer로 센다. 제품의 자동 compaction은 보조 spike(PS-05, PS-06) | 호출마다 shell 도구 끔 + 구조화 출력. 자동 compaction의 임계 설정은 보조 spike(PS-11) |
| `rag` | `base`와 같은 호출. prompt에 harness가 검색한 조각을 넣는다 | `base`와 같은 호출 |
| `agent` | 제한 모드(`--restricted`)와 도구 집합(읽기, 찾기, 검색, 쓰기, 편집) 지정. 허용은 읽기류와 `notes/` 아래 편집, 금지는 웹 도구, 명령 실행, 하위 agent, `data/` 편집. 사람 승인 없이 거부(`--permission-mode dontAsk`). step 상한은 최대 turn 수 | 작업 폴더에서만 쓰는 sandbox와 권한 프로필(beta)로 `data/` 읽기, `notes/` 쓰기. shell 도구를 켠다(제품의 agent 방식. 임의 명령을 쓸 수 있어 Claude Code보다 넓다). step 상한 flag를 못 찾았으므로 harness의 wall·token 상한으로 끊는다 |

도구가 제품마다 다르다는 사실(Codex CLI의 shell 도구는 Claude Code보다 넓다)은 「agent의 능력」이 제품마다 다르다는 뜻이다. 보고서에 적는다.

### 4.7 2026-12-02판 arm과의 대응

arm의 이름은 바뀌지 않았다. 달라진 것은 층의 구성이다.

| 2026-12-02판 | 이번 판 | 처리 |
|---|---|---|
| `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`, `np0` (층 (i)과 층 (ii) 모두) | 층 S의 같은 이름. 층 R에 `np0`를 뺀 다섯 | 층 S의 뜻은 그대로다. `agent`는 도구 loop가 성립하는 기반에서만 연다. 층 R은 새로 생겼다 |
| `np1`, `np2`, `insight`, `concept`, `ctx-trunc` (선택, 층 (i)의 dev pilot) | 층 S의 dev에서만 선택 | 층 O의 dev pilot이 선택으로 내려가면서 135M급의 dev로 옮겼다 |
| (없음) | `oracle-ctx`(진단), `base-agent`(층 R 진단) | 새로 둔다. 비교에서 제외한다 |
| 층 (i) 8B급의 모든 arm | 선택 층 O | 이전 판의 고정 주소로 가리킨다(§8.7) |

## 5. 재는 값과 장부

다섯 값은 층마다 다른 곳에서 뽑지만 같은 정의로 적는다. 제품의 호출마다 반복되는 고정 token은 `base` arm으로 재서 원값과 보정값을 함께 낸다. 시간은 같은 장치에서 통제한 값만 비교하고 호출 수와 token을 주 지표로 둔다. 층 S는 FLOPs 어림을 함께 낸다.

**PROPOSAL.** 다섯 값은 USER가 Transformer 쪽에 대해 든 측정 항목이다(§1.1). Melete에 대해 든 것은 과제 달성 정도와 e2e time이고, 모든 arm과 군에 다섯을 적는 것은 장부의 확장이다. 아래의 정확한 정의(무엇을 한 번으로 세는가, 어디서 재는가)는 작성자의 제안이다. 모든 값은 원장에서 계산하고 보고서는 원장 합계만 쓴다.

### 5.1 USER의 다섯 값

| 값 (USER) | 정의 (PROPOSAL) | 재는 곳 | 보고 |
|---|---|---|---|
| LLM 호출 수 | 모델에 보낸 요청 1건을 1호출로 센다. 층 S에서 생성 요청 1건, 로그우도 점수 요청은 후보 1개당 1건(한 요청에 묶어도 후보 수로 센다), hidden-state 추출이나 주입 forward 1건이 각각 1호출이다. agent loop의 step마다 1호출이다. 층 R에서 1호출은 제품이 모델 서버에 보낸 요청 1건이다(제품의 호출별 기록 단위). 임베딩 모델 호출은 따로 센다(`embed_calls`). 도구 실행(파일 읽기, 검색)은 LLM 호출이 아니며 도구 호출 장부에 센다. 형식 실패로 다시 보낸 요청도 센다 | 층 S: runtime의 backend 경계(allowlist 가드 뒤). 층 R: 제품의 호출별 기록(§5.4) | 구간별 합계, 질문당 평균과 분포 |
| 호출마다의 context 길이 | 그 호출에 실제로 들어간 입력 token 수. chat template, system prompt, 도구 설명, 도구 결과, 이전 step을 모두 적용한 뒤 모델이 받은 길이다. 출력 token 수와 「입력 + 출력」도 함께 남긴다. 한도(층 S는 served W, 층 R은 제품의 창)도 같이 적는다 | 같은 경계 | 구간별 최대, P50, P95, 한도 대비 비율. 호출별 원본은 원장 |
| e2e 시간 | 두 구간을 따로 잰다. 가정(D-53 추천안). **투입 구간**은 첫 조각을 받은 시각부터 마지막 조각의 처리가 끝난 시각까지, **과제 구간**은 과제를 받은 시각부터 마지막 답을 돌려준 시각까지다. 단조 시계로 재고 evaluator의 채점 시간은 넣지 않는다. 도구 실행, 색인, 재시도, 대기, 제품 프로세스의 시작은 넣는다 | 층 S: runtime. 층 R: harness | 구간별 wall, 질문당 지연의 P50과 P95. 장치·동시성·batch·캐시 상태를 함께 |
| 총 사용 token | 모든 LLM 호출의 입력 token과 출력 token의 합. **논리 token**으로 센다. 층 R은 입력(비캐시), cache 읽기, cache 쓰기, 출력, 출력 안의 thinking·reasoning을 다섯 칸으로 따로 적고 합친 값만 적지 않는다. 캐시가 재사용한 token은 따로 적고 빼지 않는다. 임베딩 모델의 입력 token은 따로 적는다 | 원장 | 입력·출력, 구간별 합계. 비캐시 입력과 cache 읽기를 괄호로 병기 |
| 과제 달성 정도 | evaluator가 채점한 과제 종류별 정답률과 응답 범주 비율(§3.5). 종류를 합친 한 점수는 보조로만 쓴다 | evaluator | 종류별 점수와 세계 단위 구간 |

장부에는 reasoning token의 열이 없어 출력 안의 thinking·reasoning은 아직 기록하지 않는다.

### 5.2 추가 장부

| 장부 | 기록할 것 | 왜 |
|---|---|---|
| 저장 증가 | 조각을 넣을 때마다의 arm state 크기(bytes, 파일 수, 색인 항목 수, record 수, 요약 길이), 구간 끝의 합계 | 방식마다 저장 구조가 다르다. P1의 schema store 증가와 같은 축으로 비교한다 |
| 색인 비용 | 임베딩 호출 수와 token, 색인 구축 시간, 색인 크기 | `rag`, `agent`, `np0`의 숨은 비용 |
| 도구 호출 | 종류별 수(쓰기, 읽기, 목록, 검색, RAG), 읽은 bytes, 쓴 bytes, 도구 실행 시간, sandbox 거부 수 | `agent`의 비용 구조 |
| 재읽기 | 조각마다 다시 읽힌 횟수(요약 갱신, 파일 읽기, 검색 결과로 다시 들어온 횟수) | 2026-11-22 기록 §3의 「학습 노출량」에 대응하는 추론 시점의 값 |
| 실패와 재시도 | 형식 실패, 재시도, 불가, INVALID의 수와 원인. 제품의 서버 재시도(관측된 수와 관측 불가를 구분) | 비용이 실패에서 나왔는지 가른다 |
| 자원 | peak RAM(또는 GPU 메모리), KV cache 크기 추정, 장치와 backend | host 재현 가능성 |
| 제품 응답의 신원 | 요청한 모델과 응답에 찍힌 모델, 제품 버전, 모델 재라우팅 이벤트, 인증 방식 | 모델이 바뀐 run을 INVALID로 가른다(V0-39) |
| 구독 한도 사용률 | batch의 앞뒤 주간·5시간 창 사용률(%p), 한도 이벤트, 중단과 재개 시각 | 하루 몫 상한의 근거(§14) |

도구 종류별로 모은 읽은 bytes와 쓴 bytes(도구 호출 행의 `ext`에는 그 호출의 인자와 결과의 bytes가 있다), 자원 줄의 peak RAM·GPU 메모리와 KV cache 크기는 장부에 열이 없어 아직 기록하지 않는다.

### 5.3 2026-11-22 기록 §3 계약과의 대응

2026-11-22 기록 §3([2026-11-22-ali-abc-evaluation.md](/home/jimmy/repos/full-continual-learning/research/2026-11-22-ali-abc-evaluation.md))은 같은 정보·계산·저장의 장부를 정했다. P0의 장부는 그 계약의 추론 시점 판이다. P1부터 학습하는 군이 같은 장부에 학습 쪽 칸을 채운다(§10).

| 2026-11-22 기록 §3의 장부 | P0에서 | 비고 |
|---|---|---|
| 외부 고유 경험 N | D의 조각 수와 root ID 목록, 순서, 공개 시점. 같은 조각의 재읽기는 N을 늘리지 않는다 | 모든 arm에 같다 |
| 외부 자료 크기 | D의 bytes와 공통 tokenizer token 수. 모델 층마다 그 모델의 tokenizer token 수도 적는다 | 분량 단계의 기준 |
| 학습 노출량 | 0(가중치 갱신 없음). 대신 재읽기(§5.2)를 적는다 | P1부터 replay, optimizer step |
| 추가 감독 | 없음. 정답, 설명, teacher 출력은 주지 않는다. 도구 결과는 자기 노트와 D에서 나온 것만 허용한다 | 외부 검색·네트워크 도구는 두지 않는다 |
| 내부 생성 | 요약, agent 노트, `np0` 추상화, `insight`·`concept`의 기록. 수와 호출·token 비용 | 생성물은 관측으로 승격하지 않는다(V0-24) |
| 계산 C | LLM 호출, token, 임베딩, 도구 실행, 색인, wall. 장치 사용 시간과 wall을 구분한다 | FLOPs 추정은 계산 계획 쪽이 쓴다 |
| 저장 S | arm state, 색인, 파일, KV cache 추정, peak 메모리 | 활성·상주·peak와 증가율을 구분한다 |

2026-11-22 기록은 같은 N에서의 품질 비교와 같은 총 C에서의 품질 비교를 모두 두라고 했다. P0에서는 같은 D(같은 N)에서 arm을 비교하고(V0-25, V0-27, V0-28), 같은 품질에서의 비용을 따로 비교한다(V0-26의 형식 D). 두 축을 한 값으로 강제하지 않고 분량별 품질–비용 곡선을 낸다.

### 5.4 층별 추출 표

다섯 값을 층마다 어디서 뽑는지 고정한다. 제품 쪽 필드는 공식 문서와 소스 열람, 이 호스트의 기록에서 필드 이름과 분포만 확인한 것이고 제품 spike(P0-T42)에서 다시 확인한다. 조사 기록 [agent-backends.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/agent-backends.md) A3.

| 값 | 층 S | Claude Code | Codex CLI | Antigravity (D-80) |
|---|---|---|---|---|
| LLM 호출 수 | backend 경계의 요청 수 | stream-json에서 주 loop의 assistant 메시지를 message id로 중복 제거해 센다. 하위 agent는 따로 센다. 구조화 출력의 재시도와 서버 재시도는 별도 열 | 제품이 남기는 호출별 기록(응답 id가 고유한 token 사용 기록)의 개수. 이벤트 출력(`exec --json`)의 turn 완료 값은 thread 누적이라 호출 수를 못 센다 | 출력 봉투의 turn 수(정의 문서 없음). stream-json의 응답 단계 수 |
| 호출마다 context 길이 | backend가 받은 입력 token | assistant 메시지마다 입력 + cache 생성 + cache 읽기 세 칸의 합 | 호출별 기록의 입력 token(cache 포함으로 보임). 서버 쪽 창은 같은 기록의 창 필드 | step 갱신의 usage(정의 문서 없음) |
| e2e 시간 | runtime의 단조 시계, 두 구간 | harness의 단조 시계로 프로세스 시작 ~ 종료. 투입 = 첫 조각 전달 ~ 마지막 조각 turn의 결과 수신, 과제 = 문항 전달 ~ 마지막 결과. 빈 호출 1회의 wall을 프로세스 시작 비용으로 따로 잰다 | harness wall과 이벤트 수신 시각. 호출별 기록 파일의 task 시작·완료 시각 | 출력 봉투의 소요 시간과 harness wall |
| 총 사용 token | 원장 합계 | 결과의 모델별 사용량(내부 호출 포함). 여러 turn 입력에서는 누적이므로 이웃한 결과의 차이로 구간 값을 만든다 | 마지막 turn 완료의 usage(thread 누적)에서 시작 시 값을 뺀다. 출력에 reasoning이 포함되는지는 기록의 표지 필드로 확인 | 출력 봉투의 총 token(정의 불명) |
| 과제 달성 정도 | evaluator | evaluator가 결과의 구조화 출력(없으면 텍스트)을 채점 | evaluator가 최종 메시지를 채점 | evaluator가 응답을 채점 |

### 5.5 제품의 고정 token과 보정

제품은 호출마다 system prompt와 도구 정의를 보낸다. 이 **고정 token** o가 D보다 클 수 있다. Codex CLI는 짧은 prompt에도 입력이 28,216 token이었다(형식 확인 호출, 2026-12-03 실측, 그중 cached 13,952). Claude Code는 도구를 끄고 짧은 system prompt를 쓰면 약 751 token이었다(입력 2 + cache 생성 749). 도구를 켠 Claude Code의 o는 미확인이며 P0-T42에서 잰다. 규모 S의 D는 2K ~ 64K token이므로 층 R에서는 D의 비용보다 제품의 고정 비용이 훨씬 클 수 있다. 이것이 층 R의 핵심 한계다.

- **측정.** 같은 모델·같은 설정으로 빈 prompt에 가까운 호출을 반복 측정해 run 시작 전에 o를 manifest에 쓴다. 이것이 층 R의 `base` arm이다. 도구 집합이 다른 arm(`agent`)은 그 도구 집합으로 따로 잰다.
- **보고.** 두 줄을 낸다. (1) 원값. (2) 보정값 = 원값 − o × 호출 수. 보정 대상은 호출마다 반복되는 접두(system prompt와 도구 정의)다. `agent`에서 도구 호출이 만든 token은 보정하지 않는다. 그것이 arm의 비용이다. 제품끼리의 비교에는 보정값을 쓰되 원값도 같은 표에 둔다.
- **줄이기.** 고정 token을 줄이는 설정(기능 끄기, 지시 파일 대체)이 얼마나 줄이는지는 spike에서 잰다(PS-08). 줄여도 「제품 그대로」에서 멀어진다는 점을 보고서에 적는다.

### 5.6 투입 구간과 과제 구간

e2e 시간은 두 구간으로 나눠 잰다. 가정(D-53 추천안). 층마다 구간의 경계가 다르다.

| arm | 층 S의 투입 구간 | 층 R의 투입 구간 | 과제 구간 |
|---|---|---|---|
| `base`, `ctx-full` | 호출 없음. 버퍼에 쌓는 시간만 | 호출 없음. D는 첫 turn에 들어간다. 그 호출은 과제 구간에 센다 | 문항에 답하는 호출 |
| `ctx-compact` | 묶음마다 요약을 갱신하는 호출 | 묶음마다 요약을 갱신하는 제품 호출 | 요약과 문항으로 답하는 호출 |
| `rag` | 조각마다 임베딩. LLM 호출 없음 | 호출 없음(색인은 harness) | 검색 + 호출 |
| `agent` | 묶음마다 노트를 쓰는 호출 2회 | 호출 없음. 파일 배치만 | 제품의 loop 전체 |
| `np0` | 조각마다 인식, 판정, 쓰기 | 돌리지 않음 | 맞는 schema를 찾고 답하는 호출 |

층 R의 `agent`와 `rag`는 투입 구간의 시간이 0에 가깝고 과제 구간에 찾는 비용이 몰린다. 그래서 두 구간을 합친 값만 비교하지 않고 구간별 값을 함께 낸다.

### 5.7 숨은 호출의 탐지와 잴 수 없는 것

층 R의 제품은 이벤트에 보이지 않는 호출(compaction의 요약 요청, 제목 생성 등)을 한다. 합계(결과의 모델별 사용량)에서 가시 호출의 합을 뺀 차이가 0보다 크면 숨은 호출이 있다고 보고 그 차이를 「숨은 token」으로 적는다(V0-38). Codex CLI는 compaction 요청이 호출별 기록으로 남는지 미확인이다(PS-11).

| 잴 수 없는 것 | 이유 | 보고 방법 |
|---|---|---|
| 서버 쪽 재시도와 내부 라우팅 | 일부만 이벤트로 보인다 | 「관측된 재시도 수」와 「관측 불가」를 구분해 적는다 |
| 숨은 호출 | 이벤트에 안 보이고 합계에만 들어간다 | 합계 − 가시 호출 합계를 숨은 token으로 보고 |
| 서버가 실제로 쓴 모델 | 요청한 모델과 다를 수 있다(안전 fallback, 재라우팅) | 요청 모델과 응답 모델을 run마다 기록. 다르면 INVALID |
| 구독 한도의 가중 | 비공개다. token이 한도 %p로 환산되는 식을 모른다 | 매 batch 앞뒤 사용률로 직접 잰다(§14.3) |
| 호출 시점의 서버 부하 | e2e 시간이 흔들린다 | 반복, 시각 기록, P50과 P95 병기. 층 S와 층 R의 시간을 같은 곡선에 올리지 않는다 |

### 5.8 list 가격 환산 비용 (참고용)

Claude Code의 결과에는 API list 가격으로 환산한 비용(`total_cost_usd`)이 나온다. 구독에서는 청구되지 않는다. 이 값은 장부에 「list 가격 환산 비용(참고용)」으로만 적고 비용이라고 부르지 않는다. 실제 청구액은 0이다. 환산 필드가 없는 Codex CLI와 Antigravity는 환산하지 않는다(가격표를 이 개정에서 확인하지 않았다). 환경에 API 키류 변수가 섞이면 구독이 아니라 API 과금으로 간다. 그래서 환경에서 제거하고 인증이 구독 로그인인지 run마다 확인한다(§13.1의 KR-11). 금액은 USD로 쓴다. 지금 장부에는 환산 비용의 열이 없어 아직 기록하지 않는다.

### 5.9 FLOPs (층 S)

층 S는 호출마다 FLOPs를 어림해 장부에 적는다. 식은 F = 2 · N_body · (T_in + T_out) · c_attn + 2 · N_emb · (T_out + 호출 수), c_attn = 1 + L · d · n / N_body다. T_in과 T_out은 입력과 출력 token 수, n은 호출의 평균 입력 길이, L은 층 수, d는 hidden 크기, N_body는 임베딩을 뺀 파라미터 수, N_emb는 어휘 × hidden이다(어림. 검색용 임베딩 모델의 FLOPs는 넣지 않았다). 값은 대상 모델의 구조 상수(조사 기록 [base-env-compute.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/base-env-compute.md) E1)에서 계산한다. 층 R은 제품 모델의 크기를 모르므로 FLOPs를 적지 않는다. TSV의 `tflop` 열이 층 S 행의 합계다.

| 모델 | 구조 상수 (층 L, hidden d, 본체 N_body, 임베딩 N_emb) | `ctx-full` 문항 1개(`near`, 입력 7,163 + 출력 40)의 FLOPs | `np0` 세계 1개(`near`, obs)의 FLOPs |
|---|---|---|---|
| SmolLM2-135M-Instruct | L 30, d 576, N_body 106.2M, N_emb 28.3M | 3.3 TFLOP | 70 TFLOP |
| SmolLM2-360M-Instruct | L 32, d 960, N_body 314.6M, N_emb 47.2M | 7.7 TFLOP | 202 TFLOP |
| SmolLM2-1.7B-Instruct | L 24, d 2048, N_body 1610.7M, N_emb 100.7M | 28.3 TFLOP | 1003 TFLOP |

## 6. 모델과 제품: 층 S, 층 R, 선택 층 O

통제된 비교는 P1과 같은 소형 모델의 층 S에서만 한다. 층 R의 제품은 모델·effort·버전을 고정하고 날짜를 붙여 참고선으로만 쓴다. 8B 공개 모델의 층 O는 선택이다. 모델 선택과 가중치 확보는 사용자 결정이다(D-19, D-55, D-82). 사용자 승인 전에는 가중치 다운로드, 임대 GPU, 유료 API를 쓰지 않는다. 구독 제품의 호출은 D-78 승인 뒤에만 한다(이 문서를 쓰는 동안 결과의 형식을 보려고 한 짧은 호출 두 번은 예외로 이미 했고 §6.5의 표에 적었다).

**PROPOSAL / ESTIMATE.** 아래 표의 사실은 2026-12-03에 Hugging Face의 config.json, 모델 카드, 저장소 메타데이터를 읽은 것이다(공개 페이지). 가중치와 tokenizer 파일은 받지 않았다. 따라서 chat template 원문과 tokenizer의 세부는 미확인이고 P0-T25에서 확인한다. 카드가 보고한 평가 수치는 카드 그대로이며 같은 조건의 비교가 아니다. 조사 기록 [base-env-compute.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/base-env-compute.md) E1.

### 6.1 세 층

| 층 | 뜻 | 쓰는 곳 | 비교의 성격 | 비용 |
|---|---|---|---|---|
| **층 S (같은 기반)** | P1이 쓸 소형 공개 가중치 모델을 자체 runtime(PyTorch, 같은 가중치 revision, greedy)으로 돌린다. 대량 readout은 GPU 인스턴스(runcrate). 종료 gate의 층 S는 CPU만으로 재현한다. 도는 곳은 클라우드의 CPU 인스턴스(runcrate의 CPU 상품이나 OCI)다. GPU에서만 되는 것은 gate로 인정하지 않는다(PROPOSAL, 읽는 방식) | 헤드라인 V0-25 ~ V0-30. P1의 같은 기반 비교(§10) | **통제된 비교.** P1의 HOPE(Sleep) 군과 Melete 군과 같은 기반이다 | 클라우드 CPU·GPU 인스턴스의 시간. 금액은 이 개정에서 어림하지 않았다 |
| **층 R (참고)** | 구독으로 쓰는 agent 제품(Claude Code, Codex CLI)을 자동으로 돌린다. 모델과 effort는 고정한다. Antigravity는 D-80을 따른다 | 비용 곡선, 참고선 | 날짜와 버전이 붙은 **참고선.** 기반이 P1의 Melete와 다르다. 통제된 비교가 아니다 | 구독의 주간 한도. 추가 금전 비용 0 |
| **층 O (선택)** | 8B급 공개 모델(D-19의 추천 Qwen3-8B 계열)을 빌린 GPU에서 돌린다. 이전 판의 「층 (i)」 | 공개 가중치의 큰 참고선이 논문에 필요해질 때만 다시 연다 | 참고선 | 클라우드 비용. 이전 판 P0 중앙값 약 USD 427의 대부분 |

층 O의 설계와 행렬(P0-R17 ~ R901)은 이전 판의 고정 주소 [18-poc-nonparametric.md (4d7e702)](https://github.com/jimmylegendary/full-continual-learning/blob/4d7e702/docs/18-poc-nonparametric.md)의 §6, §8에 있다. 다시 열려면 D-19(모델과 가중치), D-46(서빙 방식), D-64(host gate의 served W)와 비용 승인(D-04)을 새로 받아야 한다. 이 개정은 층 O를 기본 계획에 넣지 않는다.

### 6.2 후보 표 (층 S)

칸의 뜻: (a) 구조. (b) config의 context 한도. (c) 라이선스. (d) 도구 호출 형식을 카드가 말하는가. (e) 이 문서에서의 역할. 크기는 bf16 약 2 byte × 파라미터 수로 어림했다(ESTIMATE).

| 후보 | (a) 구조 | (b) context (config) | (c) 라이선스 | (d) 도구 호출 | (e) 역할 |
|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | Llama 계열. 30층, hidden 576, Q/KV head 9/3(GQA), 파라미터 134.5M, 어휘 49,152, 임베딩 공유 | 8,192 | Apache-2.0 | 카드가 지원한다고 말하지 않음(함수 호출은 1.7B에 대해서만) | **기본 후보.** P1 기반의 추천(D-01 (a), 가정(D-55 추천안)). bf16 약 0.27GB. CPU에서 쉽게 돈다 |
| SmolLM2-360M-Instruct | Llama 계열. 32층, hidden 960, Q/KV head 15/5, 파라미터 361.8M | 8,192 | Apache-2.0 | 카드가 말하지 않음 | **기본 후보.** 같은 구조라 어댑터 비용이 없다. 135M이 너무 약할 때의 1차 대안(D-01 (b)) |
| Qwen3-0.6B | Qwen3 계열. 28층, hidden 1024, Q/KV head 16/8, head_dim 128, 어휘 151,936 | 40,960(Base 32,768) | Apache-2.0 | 카드에 도구 호출 사용(Agentic Use)이 있음 | 병행 후보(기반 선택 spike가 정한다). thinking을 꺼야 한다(카드는 thinking 모드에서 greedy를 권하지 않는다). 어휘가 커서 logits 메모리 주의 |
| Granite-4.0-350M | GraniteMoeHybrid 클래스이지만 28층 전부 attention. hidden 1024, Q/KV head 16/4, 파라미터 352.4M, 어휘 100,352 | 32,768 | Apache-2.0 | 카드에 도구 호출 예시와 BFCL v3 점수(39.32)가 있음 | 병행 후보. 장문(32K)과 지시 따르기가 360M급 중 낫다. 대신 μP 계수 때문에 어댑터 비용이 든다 |
| SmolLM2-1.7B-Instruct | Llama 계열. 24층, hidden 2048, Q/KV head 32/32(MHA), 파라미터 1.71B | 8,192 | Apache-2.0 | 카드가 지원한다고 말한다(BFCL 27%) | **도구 loop가 되는 크기의 확인용.** 기반 선택 spike의 BS-1 ~ BS-7(BS-3 제외 가능)만 돌린다. 본 행렬에는 넣지 않는다(D-55가 (b)나 (c)일 때 조건부). 8K에서 KV cache 약 1.6GB |

- **served W.** 모든 후보에서 served context 한도 W는 8,192로 고정한다. Qwen3-0.6B와 Granite-4.0-350M은 더 큰 한도를 지원하지만 CPU 실행 시간이 4배로 늘지 않게 8,192로 줄여 서빙한다. 비율 칸(0.25W 등)이 후보마다 같은 token 수가 된다. 다른 W는 다른 비교이며 한 표에 섞지 않는다(D-67 (a)).
- **카드의 수치가 말하는 것.** 135M-Instruct의 카드 점수는 MMLU(cloze) 29.3, GSM8K 1.4다. 4지선다의 무작위(25%)에 가깝다. 지식이 아니라 **주어진 context에서 읽는 능력**이 이 시험의 기준이고, 135M이 그것을 하는지는 카드가 말하지 않는다. BS-1(천장)이 그것을 잰다.
- **실행 위치.** 종료 gate의 층 S는 CPU만으로 재현한다. 도는 곳은 클라우드의 CPU 인스턴스(runcrate의 CPU 상품이나 OCI, PyTorch)다. GPU에서만 되는 것은 gate로 인정하지 않는다(PROPOSAL, 읽는 방식). 대량 readout은 GPU 인스턴스(runcrate)에서 돈다(§8.4의 어림은 옛 장치를 전제한 값이다). host에서는 실제 가중치를 돌리지 않는다. 135M·360M은 12GB GPU에서 전체 미세조정도 되고(P1용) 1.7B는 LoRA나 모듈 학습만 된다. 이 내용은 P1에서 쓴다.
- **층 O의 후보.** Qwen3-8B 계열(D-19): 모델 카드의 context 32,768, Apache-2.0(모델 카드). 층 O를 열 때 다시 확인한다.

### 6.3 층 S에서 달라질 수 있는 칸

| 칸 | 135M, 360M | 1.7B (확인용) | 확인하는 곳 |
|---|---|---|---|
| `agent` | 해당 없음이 기본값이다(가정. 카드가 도구 호출을 말하지 않는다). BS-6의 완주율이 [θ_a] 이상이면 연다 | 시도. 완주율과 실패 유형을 함께 보고 | BS-6, V0-29, P0-T29 |
| `np0` | 시도. 정합 판정과 추상화가 성립하지 않으면 그 사실을 보고하고 대조군에서 뺀다 | 시도 | V0-29 |
| `ctx-compact` | 시도. 요약 형식 준수율을 함께 보고 | 시도 | BS-5, V0-29 |
| `ctx-full`, `rag`, `base` | 시도 | 시도 | V0-25 |
| 분량 칸의 token 수 | W가 8,192로 고정이라 모든 후보에서 같다 | 같음 | §3.3 |

층 S에서 어떤 arm이 해당 없음이면 P1의 같은 기반 비교에서 그 arm은 빠진다. 그 사실은 P1의 보고서에 남고 D-55(같은 기반 agent 비교를 P1에서 할지 P5에서 할지)의 입력이 된다.

### 6.4 고정, seed, 원장, 실행 위치

| 항목 | 규칙 |
|---|---|
| 모델 revision | HF commit hash, 가중치 파일 hash, tokenizer 파일 hash, chat template 문자열 hash를 session manifest에 기록한다. `revision=`을 명시하고 로컬 파일만 읽게 해 네트워크로 바뀌지 않게 한다. 불일치하면 복원을 거부한다. 후보의 revision은 §6.6 |
| 가중치 불변 | 세션 전후 가중치 hash가 같아야 한다(Contract) |
| served W | backend에 설정한 context 한도(8,192)를 기록한다. 모델이 실제로 읽는 한도 W_eff는 읽기 한계 사다리(V0-35)로 따로 잰다. 두 값을 함께 보고하고 한 비교에 섞지 않는다 |
| seed | 다섯 가지를 나눠 원장에 남긴다. 세계 생성 seed(world_seed), 새 모듈 초기화 seed(init_seed), 학습 data 순서 seed(order_seed), 학습·평가 중 sampling seed(sample_seed), harness의 질문·세션 순서와 bootstrap seed(harness_seed). 학습이 없는 P0에서 init_seed와 order_seed는 P1을 위한 자리이고, 평가는 greedy라서 sample_seed가 없어야 한다. dev와 sealed의 world_seed는 분리하고 sealed는 manifest hash에서 파생한다(§3.6) |
| 수치 허용오차 | 같은 장치·같은 batch 형태의 재실행으로 잡음 바닥 ν를 재고(§13.5) 허용오차는 ν보다 작게 약속하지 않는다. 장치를 바꾸는 복원에서는 ν > 0을 예상한다 |
| 실행 위치 1 | UJ0 종료 gate의 층 S는 CPU만으로 재현한다. 도는 곳은 클라우드의 CPU 인스턴스(runcrate의 CPU 상품이나 OCI)다. GPU에서만 되는 것은 gate로 인정하지 않는다([15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §5.1) (PROPOSAL, 읽는 방식) |
| 실행 위치 2 | GPU 인스턴스(runcrate)는 층 S의 dev와 sealed readout(대량)에 쓴다. host에서는 편집과 가중치 없는 단위 시험만 한다. 원격 연결이 끊길 수 있으므로 run 단위(unit = 세계, arm, 모델)로 쪼개고 끝났을 때 완료 표식을 남기며 재개할 수 있어야 한다(§13.4) |
| 실행 위치 3 | 층 R의 제품 호출은 host에서 한 번에 하나씩 한다. 한 batch의 run은 같은 기계에서 돈다 |
| 실행 위치 4 | 한 비교 안의 arm은 같은 장치, 같은 backend, 같은 dtype에서 돈다. CPU 인스턴스의 결과와 GPU 인스턴스의 결과를 한 비교에 섞지 않는다. e2e 시간은 장치가 다르면 비교하지 않는다 |
| 실행 위치 5 | 임대 GPU(층 O)는 기본 계획에서 쓰지 않는다. 층 O를 열면 사용자의 비용 승인 전에는 인스턴스 생성, 유료 API, GPU 사용을 하지 않는다 |

### 6.5 층 R의 제품·모델·effort 고정 규칙

| 제품 | 확인한 버전 (2026-12-03) | 무인 호출과 출력 | 구독 한도의 구조 | 창(관측) | 비고 |
|---|---|---|---|---|---|
| Claude Code | 2.1.332 | `claude -p`. 결과 json 또는 stream-json. 호출별 usage가 나온다(형식 확인 호출 1회, 입력 약 750 token) | 5시간 창과 주간 한도. 같은 한도를 Claude 앱과 공유한다 | 약 1,000,000 token | 사용자의 다른 세션이 같은 한도를 쓴다 |
| Codex CLI | 0.173.0 | `codex exec --json`. 형식 확인 호출 1회 동작(짧은 prompt의 입력 28,216 token) | 한도의 창 구조(5시간 창, 주간 창)는 플랜에 따라 다르다. 호출별 기록의 사용률은 정수 %다 | 약 828,400 token | 사용자의 다른 세션이 같은 한도를 쓴다 |
| Antigravity (`agy`) | 1.5.14 | print 모드와 json 출력이 있다. **이 개정에서 호출하지 않았다.** `--help`와 버전 출력만 읽었다 | 5시간 창과 주간 한도, 모델별 quota. 초과분은 AI credit로 넘어갈 수 있다(설정에 따름) | 미확인 | 도구를 끄는 전용 옵션이 없다. 통제가 약하다 |

**고정 규칙 (PROPOSAL).**

1. **모델 ID.** 별칭이 아니라 전체 이름으로 고정한다(별칭은 시간이 지나면 가리키는 모델이 바뀐다). 제품마다 주력 모델 하나를 쓴다(기본안). effort는 중간이다(문서에 따르면 제품의 기본값과 같다). 어느 모델을 쓸지는 사용자의 몫이고 P0-T42(제품 spike) 뒤 확정을 요청한다. 모델과 effort를 결과를 보고 바꾸지 않는다. 바꾸면 새 batch이고 이전 값과 한 표에 섞지 않는다.
2. **버전.** 제품 버전을 시작과 끝에 기록하고 자동 업데이트를 끈다. 다르면 그 구간을 INVALID로 둔다. 실험 중에는 업데이트하지 않는다.
3. **응답 모델.** 응답에 찍힌 모델이 요청한 모델과 같은지 run마다 대조한다. 다르면(안전 fallback, 재라우팅) INVALID로 표시하고 원인을 보고한다. 모델 자동 전환 옵션과 fallback 모델 지정은 쓰지 않는다.
4. **날짜.** 모든 run에 시작·종료 시각(UTC)을 기록한다. 같은 모델 ID 뒤의 서버 쪽 갱신은 알 수 없으므로 날짜가 유일한 단서다. 실험 기간을 짧게(가능하면 며칠 안) 하고 시작과 끝에 같은 canary 문항 묶음을 돌려 변화를 본다(V0-39).
5. **한 번에 하나씩.** 제품 호출은 직렬이다. 병렬은 시간과 한도 측정을 오염시킨다.
6. **문구.** §7.4의 규칙을 따른다.

**약관상의 위치 (D-78).** 구독으로 무인 실행하는 것을 명시적으로 금지하거나 허용하는 문장을 찾지 못했다는 것이 2026-12-03 조사의 결과다(공식 문서 열람, 공개 페이지. 이용약관 원문은 읽지 못했다). 조사한 내용은 이렇다. Claude Code: 공식 문서는 구독 플랜의 한도가 「ordinary, individual usage」를 가정한다고 쓰고, 제품이나 서비스를 만드는 개발자(Agent SDK 포함)에게는 API 키 인증을 쓰라고 한다. 본인 구독으로 수정하지 않은 Claude Code 바이너리에 로그인해 쓰는 것을 막지 않는다고도 쓴다. Codex CLI: 무인 사용의 기본 권고는 API 키 인증이다. 구독 로그인(ChatGPT-managed auth)을 CI/CD에서 쓰는 방법은 고급 옵션으로 있고 신뢰하는 실행기에서 한 대 또는 직렬 작업 흐름만 쓰라고 한다. 구독 로그인으로 연구 실험을 자동 실행하는 것을 직접 다루는 문장은 두 제품 모두 찾지 못했다. 선례 LongMemEval-V2는 이 위험을 이유로 구독 대신 API를 썼다고 적었다. Antigravity: 공식 약관(원문을 직접 대조)은 수정하지 않은 harness를 CLI headless 모드로 돌리는 것을 허용한다고 적는다. 이 저장소 작업의 운영 판단은 계정 위험 때문에 Antigravity의 무인 자동 호출을 하지 않는 것이며, 약관이 막아서가 아니다. 조사 기록 [agent-backends.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/agent-backends.md) A1.1 ~ A1.3, A6. 이 문서의 기본 계획은 소량·직렬·한도 보호 규칙(§14.4)을 둔 구독 실행이고, 받아들일지는 D-78에서 사용자가 정한다. 선례의 대량 자동 실행보다 훨씬 작은 규모를 쓴다.

### 6.6 후보 모델의 revision (조회 2026-12-03)

저장소 브랜치 main 기준의 commit hash다(Hugging Face API, 공개 페이지). manifest에 고정하는 값이다. 가중치를 받을 때 파일 hash를 함께 기록한다.

| 저장소 | revision | 최종 수정 |
|---|---|---|
| HuggingFaceTB/SmolLM2-135M-Instruct | 12fd25f77366fa6b3b4b768ec3050bf629380bac | 2025-09-22 |
| HuggingFaceTB/SmolLM2-360M-Instruct | a10cc1512eabd3dde888204e902eca88bddb4951 | 2025-09-22 |
| HuggingFaceTB/SmolLM2-1.7B-Instruct | 31b70e2e869a7173562077fd711b654946d38674 | 2025-04-21 |
| Qwen/Qwen3-0.6B | c1899de289a04d12100db370d81485cdf75e47ca | 2025-07-26 |
| ibm-granite/granite-4.0-350m | bd8a1497065c0d6ba1ef19af6b0d2b14bacf71c2 | 2025-10-23 |

### 6.7 기반 선택 spike (BS-1 ~ BS-7, P0-T25)

기반 선택 spike는 후보 모델마다 천장, 바닥, 12GB 학습, CPU 시간, 형식 준수, 도구 loop, 읽기 한계를 잰다. 표의 「CPU 인스턴스」는 클라우드의 CPU 인스턴스(runcrate의 CPU 상품이나 OCI)이고 「GPU 인스턴스」는 runcrate의 GPU 인스턴스다. 결과는 P1의 기반 선택(D-55)의 자료다. 임계값 θ는 자리표시자이며 dev 세계의 첫 pilot에서 정하고 봉인 전에 고정한다. 모든 시험은 greedy, 같은 세계 생성기 seed 묶음, 같은 prompt 틀로 모델만 바꾼다. 문항은 dev 세계 10개 × 질문 20개(과제 4종 × 5문항) = 200문항이다(제안). 근거 조사 기록 [base-env-compute.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/base-env-compute.md) E2.

| ID | 기준 | 절차 | 판정 (자리표시자) | 어디서 |
|---|---|---|---|---|
| BS-1 | 천장: 근거 조각을 주면 푸는가 | 질문마다 근거 조각만 context에 넣고 묻는다. 자유 생성과 후보 log-prob 선택 둘 다 채점하고 과제 종류별로 낸다 | 자유 생성의 천장이 [θ_c1] 이상이고 네 종류 모두 [θ_c1'] 이상이면 PASS. 자유 생성이 미달이고 후보 선택이 통과면 「형식 병목」 | CPU 인스턴스, GPU 인스턴스 |
| BS-2 | 바닥: 정보 없이 못 푸는가 | 근거 없음, 무관한 조각만, 정답 prior만의 대조 | 정보 없음의 정확도 ≤ 무작위 + [δ]이고 천장과의 차이 ≥ [θ_g]면 PASS. 차이가 모자라면 세계 난이도를 dev에서만 조정 | CPU 인스턴스 |
| BS-3 | 12GB에서 학습이 되는가 | LoRA(r = 16)와 모듈 stub 두 방법의 forward + backward를 길이 1K, 2K, 4K, 8K에서 1 step씩. 메모리 peak와 step 시간 기록 | peak ≤ 0.9 × 사용 가능 VRAM(길이 4K, 마이크로 배치 1) | GPU 인스턴스 |
| BS-4 | CPU에서 gate가 감당할 시간인가 | 같은 조건에서 호출 1회의 prefill과 decode를 2K와 8K에서 5회씩 재고 §8.4의 식으로 gate 시간을 계산 | gate 1회 ≤ [T_gate], 자리표시이고 하룻밤인 24시간 이하 | CPU 인스턴스 |
| BS-5 | 지시를 따르는가 | 네 형식(JSON 답, 모른다 표시 문구, 요약 상한 token 준수, 정해진 종료)을 각 50회 | 준수율 ≥ [θ_f], 제안값 0.9. 못 하면 「형식 병목」이고 모든 arm에 같이 constrained decoding을 허용할지를 사용자에게 묻는다 | CPU 인스턴스, GPU 인스턴스 |
| BS-6 | 도구 loop가 되는가 | 읽기·쓰기·검색 도구로 단순 과제(파일에서 한 줄 읽기)부터 6 step 안에 끝내는지 50회 | 완주율 ≥ [θ_a], 제안값 0.8이면 `agent`를 연다. 아니면 해당 없음과 실패 유형을 기록 | CPU 인스턴스, GPU 인스턴스 |
| BS-7 | 읽기 한계: 모델이 읽는 한도 | pass-key를 길이 1K, 2K, 4K, 8K × 위치 5곳 × 10건에서 | 길이별 정확도 곡선. 천장 gate의 W_eff 사다리(V0-35)의 사전 추정 | GPU 인스턴스 |

BS-3은 12GB에서 학습이 되는지를 거르는 선별이다. 모듈은 자리를 채우는 stub이고 실제 기제(HOPE의 기억 module)의 메모리와 속도는 P1-T04가 다시 잰다. 문항 200개에서 비율 0.5의 95% 구간은 ±6.9%p이고 과제 종류별 50문항이면 ±14%p다(어림). θ 근처의 모델은 문항을 늘려 다시 잰다. **선택 규칙(제안):** BS-1 ~ BS-4가 모두 PASS인 가장 작은 모델을 P1 기반의 자료로 낸다. BS-5나 BS-6이 FAIL이면 해당 arm(`ctx-compact`, `agent`)을 해당 없음으로 하고 이유를 P1 보고서에 적는다. 후보에는 결정 전에 가중치를 받지 않는다(D-82 승인 뒤 받는다).

**첫 실측 (2026-12-29).** SmolLM2-135M-Instruct와 SmolLM2-360M-Instruct에서 BS-1, BS-2, BS-3, BS-5, BS-6, BS-7을 실제 가중치로 한 번 쟀다. 여섯 모두 GPU 인스턴스 하나에서 돌았다(위 표가 CPU 인스턴스로 적은 BS-2도 그렇다). 그 값은 [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-29-base-spike/README.md)에 있고 여기에 옮기지 않는다. 위 표의 문턱이 자리표시라 PASS와 FAIL을 매기지 않았고 **기반을 고르지 않았다**(D-55). BS-4는 2026-12-30에 CPU 인스턴스에서 두 모델로 쟀고 값은 [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-30-exit-gate/README.md)에 있다. [T_gate]도 자리표시라 판정하지 않았다. 두 모델의 가중치는 2026-12-23의 착수 승인 뒤에 받았다. 잰 세계에는 §3.8의 알려진 한계가 있어서 transfer의 값은 하위유형으로 갈라 읽는다. 재는 도구의 설명은 [README.md](/home/jimmy/repos/full-continual-learning/experiments/p0/spike/README.md)에 있다.

**135M이 너무 약할 때의 대안 순서 (제안).** 앞 단계가 안 되고 그 이유가 확인됐을 때만 다음으로 간다. (1) 평가 방식을 바꾼다(모델은 그대로): 자유 생성 대신 후보 log-prob 선택이나 constrained decoding. 형식 병목일 때다. (2) Instruct와 Base를 바꿔 본다. (3) SmolLM2-360M-Instruct. (4) 병행 spike: Qwen3-0.6B와 Granite-4.0-350M. (5) SmolLM2-1.7B-Instruct. 도구 호출을 카드가 지원하지만 12GB GPU에서 retrofit 학습은 어렵다. 같은 기반 비교는 추론에만 쓰고 학습이 필요한 phase는 별도 계산이 필요하다.

## 7. 검증 목록 V0

V0-18 ~ V0-30은 번호와 뜻을 유지하고 바뀐 것은 표시한다. V0-31 ~ V0-41을 더한다. 판정 규칙은 형식만 이 문서에 쓰고 값은 P0-T36에서 봉인한다. 두 묶음이 있다. 시험대의 계약(V0-18 ~ V0-24, V0-30 ~ V0-33, V0-36, V0-38, V0-39, V0-41)과 기준선과 참고선의 질문(V0-25 ~ V0-29, V0-34, V0-35, V0-37, V0-40)이다.

**PROPOSAL.** 모든 항목은 NOT RUN이다. 등급은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3의 정의를 따르고 주장 단위로 준다. P0에는 가중치 갱신이 없으므로 등급 2의 필요 증거 「실제 갱신」은 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는다(D-17의 새 읽기, 사용자 확인 대기. MD-1202-F). 이 읽기가 거부되면 V0-25 ~ V0-29의 상한은 1이 된다. **층 R의 값에는 등급을 올리는 주장이 없다.** 층 R의 값은 「참고선」 표지가 붙고 등급 필드는 계약 항목(격리, 장부)에만 찍는다. 판정 형식 A ~ E는 §7.2다.

### 7.1 V0 정의표

**V0-18 ~ V0-30 (번호와 뜻 유지).** 마지막 열이 이번 판에서 바뀐 곳이다.

| ID | 검증하는 것 | 지표 | 판정 형식 | 확정 시점 | 등급 상한 | 이번 판에서 |
|---|---|---|---|---|---|---|
| V0-18 | 결정성과 재현: 같은 D, Q, arm, 모델, 장치, seed에서 같은 답과 같은 장부가 나온다 | 답의 일치율, 장부 필드(호출 수, token, 도구 호출)의 일치, 수치 차이와 잡음 바닥 ν | C | 정의는 이 문서. ν의 값은 P0-T51 | 1 | 층 S에 적용. 층 R은 비결정적이므로 잡음을 V0-37로 잰다 |
| V0-19 | 누수와 바닥: 정답과 근거 목록이 runtime과 agent 도구에 닿지 않고, D 없이는 풀리지 않는다 | oracle 접근 audit 건수(0이어야 한다), sandbox 밖 접근 거부 건수, `base`와 `base-agent`의 과제 종류별 점수와 바닥 기준, 오염 probe 결과 | C (바닥 보고는 E) | 기준값은 P0-T36 봉인 전 | 1 | 층 S에 적용. 층 R의 격리는 V0-32. 누수 점검표는 L1 ~ L12(§3.6). L3의 통과가 뜻하는 것, 알려진 한계, 감사의 나머지 점검도 §3.6에 있다 |
| V0-20 | 예산과 장부의 무결: 모든 LLM 호출, 임베딩, 도구 호출, 저장 변화가 원장에 남고, 보고서의 다섯 값이 원장에서만 계산되며, 두 구간이 겹치지 않는다 | 원장 합계와 보고서 합계의 차(0이어야 한다), 기록 누락 시험(주입한 누락을 잡는가), 상한을 넘은 실행의 INVALID 처리 | C | 상한 벡터는 P0-T36 | 1 | 층 S의 예산 상한. 층 R은 예산 상한 대신 한도 보호(V0-33)와 usage 합계(V0-31) |
| V0-21 | 저장과 복원: 모든 arm의 state(버퍼, 요약, 색인, 파일, record)가 save, runtime 종료, 재시작, restore 뒤 같은 답을 낸다 | 재시작 전후 프로세스 ID, 답의 일치(허용오차 ν), revision 불일치 거부, 원자적 commit의 중단 시험 | C | 허용오차는 P0-T51 | 1 | **층 S만.** 제품 세션은 저장·복원 대상이 아니다 |
| V0-22 | 정보의 수정·삭제 뒤 재평가: 철회한 조각 없이 재구성한 state가 「그 조각 없이 처음부터 넣은 state」와 같고, 그 조각에 기대던 답만 바뀐다 | state 동등(생성물이 있는 arm은 재생성의 비결정성을 따로 표시), 근거 과제의 답 변화율, 무관 과제의 답 유지율, 쓰기 집합 밖 state의 hash 동일 | C (무관 과제 유지는 B) | 이 문서 | 1 | **층 S만** |
| V0-23 | arm 동등 경로: 모든 arm이 같은 CLI, 같은 session 프로토콜, 같은 evaluator를 쓰고 `--arm`과 manifest만 다르다. `--group hope`·`melete`는 P0에서 거부된다 | arm manifest hash, 경로 trace 비교, dev 조정 횟수 원장 | C | 이 문서 | 1 | 층 S와 층 R 모두. 층 R은 제품 backend 어댑터를 거친다 |
| V0-24 | 생성물과 관측의 분리: 요약, agent 노트, 추상화 문장이 관측(D의 조각)으로 승격되지 않고 근거 root로 세어지지 않는다 | 근거 root 목록에 들어간 생성물 건수(0이어야 한다), origin 태그 누락 건수 | C | 이 문서 | 1 | 층 R의 `notes/`와 요약도 generated다 |
| V0-25 | 분량이 늘 때 어느 방식이 언제 무너지는가 | arm × 과제 종류별로 분량 칸의 정답률 곡선, 응답 범주 비율(불가 포함), 「무너짐」 지점(사전에 정한 규칙: 정답률이 [q]보다 낮아지는 첫 칸, 또는 불가) | E(곡선 기술), arm 쌍의 주장은 A | [q]는 P0-T36 | 2. 주장 단위로 조건을 채우면 3 시도 | **층 S의 헤드라인.** 층 R은 곡선을 참고선으로 그리되 주장이 아니다 |
| V0-26 | 방식마다 비용 구조가 어떻게 다른가 | arm × 분량별 호출 수, 호출마다의 context 길이 분포(최대, P50, P95), 총 token, 두 구간의 e2e 시간, 저장 증가, 도구 호출. 같은 품질 [q*]에 이르는 비용 | E(기술), 같은 품질의 비용 비교는 D | [q*]는 P0-T36 | 2. D 형식의 주장은 3 시도 | 층 S 헤드라인. 층 R은 호출·token·시간의 규모와 곡선을 참고선으로 낸다. 층 S와 층 R의 시간과 token은 같은 곡선에 올리지 않는다 |
| V0-27 | 과제 종류별 차이 | 과제 종류별 arm 순위와 차이, `revise`의 stale 비율, `transfer`의 lure 오답 비율 | A + B | [δ], [ε]는 P0-T36 | 2. 3 시도 | 층 S |
| V0-28 | 가장 강한 대조군: 같은 예산 상한에서 `np0`가 `agent`, `rag`, `ctx-compact`보다 나은가, 아니면 단순한 방식으로 충분한가 | 과제 종류별 정답률의 arm 쌍 차이, 보호 지표(다른 과제 종류, 되묻기 정확도가 나빠지지 않는가), 같은 품질의 비용 | A + B (비용은 D) | 대비 목록과 K는 P0-T36 | 2. 3 시도. 어느 결과도 Melete의 주장이 아니다 | 층 S의 같은 기반에서만. 해당 arm이 해당 없음이면 그 쌍은 빠진다 |
| V0-29 | **기반 후보의 차이:** 층 S의 후보(135M, 360M, 병행 후보)에서 어느 arm이 성립하고 어느 칸이 달라지는가 | arm별 성립 여부(형식 준수율, 도구 호출 형식 준수율, 해당 없음의 이유), 천장 gate 통과표, 같은 단계 비율에서의 곡선 비교 | E | BS-1 ~ BS-7 뒤 | 2 | **뜻이 바뀜.** 이전 판은 「층 (ii)의 135M급과 1.7B급」이었다. 후보를 넓히고 1.7B는 확인용으로 내렸다 |
| V0-30 | host 재현(Product): UJ0이 처음부터 끝까지 돈다 | 자동 E2E 스크립트의 완주 기록, 실측 소요 시간, 새 디렉터리에서 재현 절차를 따른 기록 | C | 이 문서 | 1 (Product 확인) | **범위가 바뀜.** 층 S: UJ0 ① ~ ⑦을 host에서 핵심 arm(`agent`는 BS-6이 열 때만) × 분량 3칸 × 과제 4종과 되묻기 × 렌더링 둘 × 모델 둘로. 층 R: gate 묶음(세계 1 × arm 5 × 칸 1 × 제품 2)이 실제 제품으로 ① ~ ⑤를 끝까지 돈다 |

**V0-31 ~ V0-41 (이번 판에서 새로 둔다).**

| ID | 검증하는 것 | 지표 | 판정 형식 | 확정 시점 | 등급 상한 |
|---|---|---|---|---|---|
| V0-31 | 제품 usage의 합계 일치: 층 R의 호출별 usage의 합이 제품이 낸 총계와 맞는다 | 호출별 합과 총계의 상대 차, 호출 수 대조(단계 수와 호출별 기록 수), 차이는 숨은 호출로 분류한 뒤 남는 값 | C | 허용 차이는 P0-T42 뒤. 확인은 gate 때 | 1 |
| V0-32 | 격리 확인: 사용자 설정·메모리·hook·MCP·skill·지시 파일이 제품 실행에 섞이지 않았다 | 시작 이벤트의 도구·MCP·plugin 목록(지정한 것만), 첫 요청의 입력 token = 빈 호출 기준 o와 같음(허용오차), 폴더 밖 읽기·쓰기를 일부러 지시한 시험의 거부율(100%), 웹·네트워크 도구 호출 0건, 환경의 API 키류 변수 0개, 인증 방식 = 구독 로그인 | C | o와 허용오차는 P0-T42 뒤 | 1 |
| V0-33 | 한도 보호 장치의 동작: 시작 전 점검, 하루 몫, 중단선, 재개, 우회 금지 | 주입한 사용률(60%, 하루 몫 10%p, 80%와 70%)에서 시작 거부와 중단이 일어나는가, 한도 도달 시 다른 계정·모델·API 키·제품으로 넘어가는 시도 0건, 같은 run ID로 재개, 실제 사용률 읽기 1회 성공(두 제품). 주입은 사용률을 읽는 부분만 시험용 값으로 바꾼다 | C | 값은 D-81에서 사용자가 정한 뒤 P0-T43 | 1 |
| V0-34 | 천장 gate의 동작: 기반·모드·칸마다 천장의 Wilson 하한이 [θ_ceil] 이상인 칸만 그 기반의 헤드라인에 들어간다 | 칸별 천장 표(값, 문항 수, 통과 여부), 헤드라인에 들어간 칸 = 통과한 칸(검사기가 대조), 미통과 칸의 진단 보고 | C(절차), E(천장 값) | [θ_ceil], n_min은 P0-T36 봉인 전 | 1 |
| V0-35 | 읽기 한계 사다리: 모델이 실제로 읽는 한도 W_eff | 길이별 정확도, W_eff, W_eff / W_config. W_eff < 0.85 × W_config면 `ctx-full`의 `near` 칸에 표지 | E | 기준 [0.9]는 P0-T36 | 2 |
| V0-36 | 정답 표지가 학습자에게 새지 않음 | learner 파일 다섯이 다 있고 레코드가 있다. 거기에 oracle 키·표지 값·id 0건, 질문 안의 자기 정답 0건(전제에 정답 색이 드는 문항은 따로 센다), runtime 프로세스의 oracle 경로 접근 거부, 보고용 baseline 둘(`new-name-rule`의 case 예측 정확도, 세션 시작 = 전환 baseline의 정밀도·재현율) | C(0건), E(baseline 값) | 0.8 경고선은 [자리표시자]. P0-T50 | 1 |
| V0-37 | 같은 실행의 반복 잡음 | 층 S: 같은 manifest 2회의 출력 token id 일치와 요인별(스레드, batch, 장치) 판정 일치율·로그우도 차이. 층 R: 같은 세션 반복의 답 일치율, 출력·thinking token과 시간의 변동계수, canary의 시작·끝 차이 | E (층 S의 같은 장치 재현은 C) | P0-T51 | 층 S 1, 층 R 참고선 |
| V0-38 | 고정 token 보정과 숨은 호출 탐지 | 제품·설정별 빈 호출 기준 o, 원값과 보정값의 쌍, 숨은 token(합계 − 가시 호출 합계) | C(두 값의 병기와 계산), E(값) | P0-T42 | 1 |
| V0-39 | 제품·모델·버전의 고정과 변경 감지 | 응답 모델 = 요청 모델인 run 비율(100%), 시작·끝의 제품 버전 일치, 재라우팅 이벤트 0건, canary의 시작·끝 일치율 | C | 허용 일치율은 P0-T36. 읽는 이벤트는 P0-T42 | 1 |
| V0-40 | 문항을 묻는 방식의 차이: 층 R의 세션과 단독 호출 | `ctx-full`과 `rag`에서 세계 1개의 같은 문항 12개를 세션과 문항마다 새 프로세스로 물었을 때의 정답률 차와 token 차 | E | P0-T51 | 참고선 |
| V0-41 | 층 혼합 금지(보고서 검사기): 층 S와 층 R을 같은 곡선·표에 시간·token으로 겹치지 않는다 | 층 R의 표마다 제품·버전·모델·effort·날짜와 「서로 다른 모델 크기·학습·내장 지시를 가진 제품」 문장이 같은 쪽에 있는가, 금지 문구 0건 | C | 금지 문구 목록은 P0-T33 | 1 |

**H-SAMPLE·H-COMPUTE와의 관계.** P0는 헌장 [01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md) §4의 두 명제를 시험하지 않는다. 두 명제는 학습하는 모델의 성질이고, P0의 비용 곡선(V0-26)은 그 명제를 시험할 때 쓰는 Transformer 쪽 기준선이다.

### 7.2 판정 규칙의 형식과 확정 시점

판정 규칙은 형식만 이 문서에 둔다. 대괄호 값은 P0-T36에서 dev pilot의 분산으로 처음 정해 봉인 manifest에 쓰고 사용자가 승인한다. 대괄호 값은 최소 효과 [δ], 한도 [ε], 품질 수준 [q]와 [q*], seed 수 [n_seed], 다중 비교 방법, bootstrap 반복 수 [B_boot], 천장 기준 [θ_ceil], 허용오차, 「무너짐」의 기준이다. 봉인 hash의 시각이 sealed cohort 생성 기록보다 앞서야 하고(sealed seed를 manifest hash에서 파생하므로 구조로 강제된다, §3.6), 결과를 본 뒤 값을 고치지 않는다. 고치면 새 gate_id를 만들고 이전 gate는 FAIL이나 INCONCLUSIVE로 남긴다.

| 형식 | 쓰는 곳 | 규칙 |
|---|---|---|
| A 대조 우위형 | arm 하나가 다른 arm보다 낫다는 주장 | 세계 단위 paired bootstrap 95% 구간의 하한이 0을 넘고 평균 차이가 [δ]를 넘으면 PASS |
| B 보호형 | 함께 지켜야 하는 지표(다른 과제 종류, 무관 과제의 유지, 되묻기 정확도) | 같은 방식의 구간의 하한이 −[ε]보다 크면 통과. 하나라도 어기면 평균 향상으로 상쇄하지 않고 FAIL |
| C 계약형 | 상태, 장부, 누수, 경로, 분리, 격리의 계약 | 사전에 나열한 검사 항목이 전부 PASS(통계 없음. 효용 판정이 아니다) |
| D 비용–품질형 | 같은 품질에서의 비용 비교 | 사전 지정 품질 [q*]에서 비용(호출, token, 과제 구간 시간 가운데 manifest가 고른 것) 차이의 구간 하한이 0을 넘고 품질은 대조 대비 −[ε] 이내. 과제 종류별로도 방향이 같아야 한다 |
| E 기술형 | 기준선 곡선, 기반 후보 비교, 바닥과 천장 보고, 층 R의 모든 값 | 판정을 내리지 않고 효과 크기, 구간, 실패 사례를 보고한다. 문구는 「관찰했다」까지 |

- **통계 단위.** 세계(하나의 D와 그 Q 묶음)가 독립 표본 단위다. 한 세계 안의 문항 반복은 독립 표본으로 세지 않는다. 모든 arm이 같은 세계의 같은 문항을 푸는 쌍 비교다. 세계를 복원 추출하는 percentile cluster bootstrap(반복 수 [B_boot], 제안 10,000)과 Holm 보정을 쓰고, 구조 family와 band 구성으로 층화한다. 「불가」 칸은 쌍 차이에서 빼고 개수를 보고한다. 필요한 세계 수는 §3.10의 식으로 pilot의 σ에서 정한다(D-05).
- **봉인 manifest의 필수 항목 11개.** 아래 11개를 봉인한다. 층 R에서는 제품·버전·모델·effort, 문항 부분집합, 지시문의 hash, 한도 보호값(D-81)이 더 들어간다.

| 번호 | 항목 | 내용 |
|---|---|---|
| 1 | 가설과 대비 | 대비 목록(arm 쌍, 종류, 칸, 렌더링 처리, 기반), 판정 형식, δ, ε, α, 검정력, 대비 수 K |
| 2 | 생성기 | commit hash, 매개변수 표, 이름 어휘와 template bank의 hash, tokenizer 개정 hash |
| 3 | 분할 계획 | dev seed 목록, sealed seed 파생식, 세계 수, 칸과 렌더링, band 할당, 칸별 문항 수 |
| 4 | 프롬프트와 채점 | 틀의 hash, 답 추출 규칙, 보류 정규식(엄격과 느슨), decoding, 재시도 한도 |
| 5 | arm 설정 | arm manifest hash, 예산 벡터와 허용오차, dev 조정 횟수의 상한과 실제 횟수 |
| 6 | gate 결과 | [θ_ceil], 기반과 모드별 칸 통과표, W_eff, 대체 규칙의 적용 이력 |
| 7 | 통계 계획 | 단위, 추정량, B_boot와 seed, 보정, σ 계산의 입력과 n, [n_seed], n_min |
| 8 | 지표 정의 | 무너짐 기준 [q], 같은 품질 [q*], 유지와 간섭의 정의 |
| 9 | 누수 점검 기록 | L1 ~ L12의 dev 결과와 통과 판정 |
| 10 | 분석 코드 | 분석 스크립트와 보고서 템플릿의 commit hash, 금지 문구 목록 |
| 11 | 유효 범위 | L7의 유효 날짜와 「이 정보 원천, 이 모델, 이 분량 단계, 이 seed 집합에서」 범위 태그 |

- **바꾸면 안 되는 것.** 대비 목록, 판정 형식, δ, ε, α, gate 칸 정의와 θ_ceil, 문항 포함과 제외(모든 제외는 L11, L12 같은 기계적 기준만), arm 설정·프롬프트 틀·답 추출 규칙·보류 정규식, 세계 수·칸·렌더링·band 할당, B_boot와 bootstrap seed, 「무너짐」 기준, 어떤 지표를 primary로 보고하는가. 바꿔도 되는 것은 그림과 표의 배치, 「exploratory」 표지를 단 추가 분석(보정 없음을 명시), 결과와 무관함을 재현 시험으로 먼저 보이고 새 gate_id와 새 cohort에서 다시 돌리는 오류 수정이다.
- **결과 상태.** PASS / FAIL / INCONCLUSIVE / BLOCKED / NOT RUN([08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §8). 통계적으로 유의하지 않음은 동등성이 아니다.
- **등급 3을 시도하려면** 그 주장이 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3의 조건을 모두 채워야 한다: 봉인 manifest, fresh locked cohort, 같은 예산 상한의 대조(§4.2), 구조 family 2종 이상(lure 포함, §3.2), 사전 명세 충분 seed, 독립 검토. 하나라도 못 채우면 그 주장은 등급 2다. sealed readout을 P0 종료 gate에 넣을지는 D-18이다. 층 S의 sealed readout만 이 경로에 있고 층 R은 들어가지 않는다.
- **문구.** 「이 정보 원천, 이 모델, 이 분량 단계, 이 seed 집합에서」라는 범위 태그를 붙인다. 「schema가 형성됐다」, 「schema 이득」, 「Melete가 낫다」, 「학습 한계를 넓혔다」는 P0의 어떤 결과에도 쓰지 않는다.

### 7.3 2026-11-18판 V0-1 ~ V0-17의 대응

이전 판의 번호는 같은 번호로 다른 뜻을 주지 않는다. 「유지」는 이번 판에 새 번호로 이어진다는 뜻이다.

| 이전 번호 | 이전 판에서 검증하던 것 | 처리 | 지금의 자리 |
|---|---|---|---|
| V0-1 | schema 형태 기억 대 사례·검색 기억(2×2 표면/구조) | P1 이후로 이동 | B Schema(2026-11-22 기록 §5)와 P1의 같은 기반 비교. P0의 `transfer` 과제(V0-27)는 원인을 가르지 않는다 |
| V0-2 | 분해 기억 대 단일 기억(ABA) | P1 이후로 이동 | TR-1의 장기 유지(2026-11-22 기록 A3), P3 |
| V0-3 | context gating과 wrong-schema swap | P1 이후로 이동 | B Schema의 인과 개입, context switch(P1 v0, P3) |
| V0-4 | 생명주기 판정(update 대 create) | P1 이후로 이동 | context switch와 형성(P3), N-4, D-57 |
| V0-5 | version 계보와 되돌리기 | P1 이후로 이동 | schema store의 version 계약(P1, P4). P0에서는 `np0` state의 저장·복원이 V0-21에 들어 있다 |
| V0-6 | 보존 예산 아래 eviction | P1 이후로 이동 | schema store(P4) |
| V0-7 | source 삭제 계약 | 유지(넓힘) | V0-22. NP state 한정에서 모든 arm의 state로 넓혔다 |
| V0-8 | 익숙함 기반 경로 선택(H-COMPUTE의 NP판) | P1 이후로 이동 | system 1/2의 계산 배분(P2) |
| V0-9 | 적은 사례의 성급한 일반화와 수정(H-SAMPLE의 NP판) | P1 이후로 이동 | TR-1 A1(목표 성능까지의 정보), P1 ~ P2 |
| V0-10 | 관심·수준 admission | P1 이후로 이동 | 선택적 조절(P3) |
| V0-11 | Sleep-NP | P1 이후로 이동 | §11.5 |
| V0-12 | 발견(ET-0) | P1 이후로 이동 | §11.1. ET-0 도구 준비는 P1 ~ P2. 가정(D-48 추천안) |
| V0-13 | 잠재 artifact(NP-1) | P1 이후로 이동 | §11.6. `np1`은 선택 arm으로 남지만 저장·재적재·합성 시험은 이월 |
| V0-14 | (선택) frozen LLM 내부 schema 중첩 관찰 | P1 이후로 이동(선택) | §11.3 |
| V0-15 | ET-3p 절차 완주 | P1 이후로 이동 | §11.4, P4 |
| V0-16 | P1 base급(135M급)에서 NP-1 성립 | 유지(넓힘) | V0-29. NP-1 하나에서 모든 arm의 성립 여부로, 135M급 하나에서 기반 후보(135M, 360M, 병행 후보)로 넓혔다 |
| V0-17 | 생성물과 관측의 분리 | 계약 부분은 유지, 효용 부분은 P1 이후로 이동 | 계약은 V0-24. 고착과 drift(효용)는 B Schema와 P3 |

### 7.4 층 R의 값에 쓰는 문구 (V0-41의 규칙)

층 R의 값은 「제품·버전·모델·effort·날짜가 붙은 참고선」이다. 표 머리와 그림 범례에 그 다섯을 항상 적고, 같은 쪽에 「서로 다른 모델 크기·학습·내장 지시를 가진 제품」이라는 한 문장을 둔다.

| 허용하는 문구 | 쓰지 않는 문구 |
|---|---|
| 「제품 agent가 같은 D와 Q에서 낸 값(참고)」 | 「Melete가 Claude Code나 Codex CLI보다 낫다(못하다)」 |
| 「호출 수·token·시간의 규모 비교」 | 「같은 조건에서」, 「공정한 비교」, 「통제된 비교」 |
| 「이 날짜와 이 버전에서 관찰했다」 | 「제품 A가 제품 B보다 낫다」(세계 4개에서는 가설 검정을 하지 않는다) |
| 「층 S의 같은 기반 값과 나란히 보고한다」 | 층 S와 층 R의 e2e 시간이나 token을 같은 곡선에 겹치기 |

절대 비교하지 않는 것은 층 R과 층 S의 e2e 시간(장치와 서버가 다르다)과 곡선의 겹침이다. 층 R의 token과 층 S의 token은 tokenizer가 다르므로 논리 token으로 병기하되 곡선을 겹치지 않는다. 제품의 고정 token(Codex CLI 약 28K 등)은 「제품 내장 지시·도구」로 따로 표기해 D의 비용과 섞지 않는다. 보고서에 「구독 로그인으로 수정하지 않은 바이너리를 사용자 본인의 실행기에서 실행했다」를 적는다.

## 8. 실행 행렬

행렬은 새 TSV [p0-exec-matrix-v2.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/p0-exec-matrix-v2.tsv)다. P0-R902부터 P0-R1461까지 560행이다. 기본 계획(필수, 작게)에서 층 S는 호출 약 235K와 논리 입력 약 178M token이고, 층 R은 호출 약 8.1K와 논리 입력 약 196M token이다. 모든 수는 실행한 결과가 아니라 계획용 규모이며, 식은 §8.3에 있다.

**ESTIMATE / NOT RUN.** world 수와 seed 수는 봉인 manifest의 값이 아니다. 봉인 값은 dev pilot의 분산으로 P0-T36에서 처음 정하고 사용자가 승인한다. 금액은 쓰지 않는다. 기본 계획의 클라우드 비용은 0이므로 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 받을 금액이 없다. 그 문서의 호출·token 입력은 이 행렬로 다시 계산해야 한다(§8.7의 대응표).

### 8.1 읽는 법과 TSV 열의 뜻

한 줄은 묶음 안에서 (층, 모델 또는 제품, arm, 칸, 렌더링)의 한 조합이다. 층 S의 dev와 sealed 줄은 세계 수를 곱한 합이다. 칸이 여럿인 줄은 같은 run의 연장이다. 전체 시간선을 한 번 읽고 칸 경계에서 state를 복사(snapshot)해 문항을 묻기 때문에 투입 구간의 호출은 칸 사이의 증분만 센다. 문항은 그 칸에서 유효한 것 전부를 센다. `base`와 `oracle-ctx`는 칸마다 새로 생긴 문항만 센다(앞 칸의 문항은 앞 칸의 줄에 있다). 층 R의 한 줄은 세션 수를 곱한 합이다. 한 세션은 세계·arm·칸·렌더링·제품 하나에서 문항 12개를 차례로 묻는 것이다.

지금 있는 두 arm(`base`, `ctx-full`)은 과제가 state를 바꾸지 않으므로 state를 복사하지 않고 같은 세션에서 묻는다. 앞 칸의 문항을 다시 묻지 않는 것은 요청이 앞 칸과 byte로 같을 때뿐이고, 한 칸의 문항이 모두 옮길 수 있는 것이면 그 칸은 다시 묻는다. 그때 호출이 표보다 는다.

| 열 | 뜻 |
|---|---|
| `run_id` | `P0-R902`부터. 이전 판의 `P0-R01` ~ `R901`과 겹치지 않는다 |
| `bundle` | 묶음 이름. spike-base, spike-product, gate-S, dev-S, sealed-S, gate-R, readout-R, noise-R, agy-R, scaleL-R, noise-S(§8.2) |
| `status` | `core`(기본 계획에 든다), `conditional`(조건이 맞을 때: 도구 loop 성립, D-55의 병행, D-80), `optional`(선택: 규모 L, 선택 arm) |
| `plan_min` | 이 줄이 들어가는 가장 작은 규모. `small`, `std`(over4 칸), `large`(over8 칸) |
| `scales_with_plan` | `yes`면 규모 「기준」에서 세계 수가 2배, 「크게」에서 4배다(dev 20과 40, sealed 80과 160). `no`면 규모와 무관하다(gate, spike, 층 R) |
| `layer` | `S` 또는 `R` |
| `model_or_product` | 층 S는 `135m`, `360m`, `qwen3-0.6b`, `granite-350m`, `1.7b`. 층 R은 `claude`, `codex`, `agy` |
| `where` | `host`, `노트북`, `구독(host에서 호출)`, `사람이 직접` |
| `arm`, `tier`, `rendering` | §4의 arm 이름(spike 줄은 항목 번호 BS-n, PS-n, gate의 단계 UJ0-6, UJ0-7), 칸(`in`, `near`, `over2`, `over4`, `over8`, 규모 L의 `L085`, `L200`, 해당 없으면 `na`), 렌더링(`obs`, `doc`, `na`) |
| `worlds`, `runs` | 세계 수. 층 S에서 `runs`는 그 (arm, 렌더링)의 첫 칸 줄에만 세계 수를 쓰고 뒤 칸 줄은 0이다(같은 run의 연장). 층 R에서 `runs`는 세션 수다 |
| `d_tokens`, `pieces_per_world`, `q_per_run` | 그 칸의 D의 token 수, 조각 수(그 렌더링의 길이로), run(세션)당 문항 수 |
| `calls_feed`, `calls_task` | 투입 구간과 과제 구간의 LLM 호출 수(세계 수나 세션 수를 곱한 값). 층 R은 제품의 호출 수(§5.1) |
| `tokens_in`, `tokens_out` | 논리 입력 token(cache 읽기 포함)과 출력 token의 합 |
| `embed_calls` | 임베딩 모델의 호출 수(LLM 호출과 따로) |
| `tflop` | 층 S 행의 FLOPs 어림(TFLOP, §5.9). 층 R은 비어 있다 |
| `time_h_feed`, `time_h_task`, `time_h` | 투입 구간, 과제 구간, 합의 시간(시간 단위, 직렬 합). 처리량 가정은 §8.3과 §8.4. 낙관은 층 S에서 × 0.67, 비관은 × 2, 층 R에서 낙관 × 0.5, 비관 × 2로 어림한다 |
| `formula`, `note` | 식의 위치와 줄의 설명(해당 없음과 불가의 이유 포함) |

이 TSV의 모든 수는 ESTIMATE이고 NOT RUN이다. 생성 스크립트는 저장소에 두지 않았다. §8.3의 식과 가정으로 다시 만들 수 있다. 해당 없는 칸은 0이다. `ctx-full`의 `over2` 줄은 불가라서 호출이 0이다. `agent` 줄은 `conditional`이고 도구 loop가 성립하지 않으면 열지 않는다. 둘 다 `note`에 이유가 있다. 층 S의 `agent` 줄은 모델과 관계없이 `conditional`이다. 360M의 sealed 줄 전체는 P1이 135M과 360M을 병행하기로 정할 때(D-01, D-55)만 열리는 `conditional`이다.

### 8.2 묶음 요약 (규모 「작게」, 필수 줄만)

기본 계획의 합이다. 규모 「작게」는 dev 세계 10, sealed 세계 40이고 층 R readout은 세계 4다. 층 S의 모델은 dev까지 135M과 360M이고 sealed는 135M이다. 층 R readout의 세계 4개는 sealed 세계의 앞 4개다(§12.5의 선택 바). gate 묶음의 세계는 dev 세계 1개다. 합계의 시간(h)은 직렬 합이며 장치(host, 노트북, 구독 제품)가 다른 줄을 더한 값이라 벽시계가 아니다.

| 묶음 | 위치 | 행 수 | run 수 | 호출 수 | 논리 입력 token | 출력 token | 임베딩 호출 | 시간(h) |
|---|---|---|---|---|---|---|---|---|
| 기반 선택 spike | host, 노트북 | 20 | 20 | 5,146 | 5.96M | 0.23M | 0 | 2.4 |
| 층 S gate (UJ0 ① ~ ⑦) | host | 70 | 38 | 5,258 | 2.67M | 0.16M | 2,684 | 3.8 |
| 층 S dev pilot (세계 10) | 노트북 | 72 | 280 | 79,274 | 72.80M | 2.74M | 32,120 | 22 |
| 층 S sealed readout (세계 40) | 노트북 | 33 | 440 | 145,108 | 96.68M | 4.94M | 64,240 | 38 |
| 층 S 반복 잡음 | host, 노트북 | 9 | 18 | 252 | 0.25M | 10.1K | 84 | 0.16 |
| **층 S 쪽 합계(기반 선택 spike 포함)** | | 204 | 796 | 235,038 | 178.36M | 8.08M | 99,128 | 66 |
| 제품 spike | 구독(host에서 호출) | 13 | 17 | 17 | 0.81M | 6.7K | 0 | 0.28 |
| 층 R gate 묶음 | 구독(host에서 호출) | 10 | 10 | 296 | 7.16M | 46.5K | 0 | 1.2 |
| 층 R 규모 S readout (세계 4) | 구독(host에서 호출) | 52 | 208 | 6,832 | 167.81M | 1.08M | 0 | 29 |
| 층 R 반복 잡음 | 구독(host에서 호출) | 18 | 48 | 944 | 20.61M | 0.15M | 0 | 3.8 |
| **층 R 쪽 합계(두 제품 합)** | | 93 | 283 | 8,089 | 196.38M | 1.28M | 0 | 34 |

묶음마다의 run ID 범위와 쓰는 작업이다.

| 묶음 | run ID 범위 | 행 수 | 필수 | 조건부 | 선택 | 위치 | 쓰는 작업 |
|---|---|---|---|---|---|---|---|
| spike-base | P0-R902 ~ R936 | 35 | 20 | 15 | 0 | host, 노트북 | P0-T25 |
| spike-product | P0-R937 ~ R949 | 13 | 13 | 0 | 0 | 구독(host에서 호출) | P0-T42 |
| gate-S | P0-R950 ~ R1035 | 86 | 70 | 16 | 0 | host | P0-T27 ~ T39 |
| dev-S | P0-R1036 ~ R1221 | 186 | 116 | 20 | 50 | 노트북 | P0-T36 |
| sealed-S | P0-R1222 ~ R1351 | 130 | 55 | 75 | 0 | 노트북 | P0-T37 |
| gate-R | P0-R1352 ~ R1361 | 10 | 10 | 0 | 0 | 구독(host에서 호출) | P0-T45 |
| readout-R | P0-R1362 ~ R1413 | 52 | 52 | 0 | 0 | 구독(host에서 호출) | P0-T46 |
| noise-R | P0-R1414 ~ R1431 | 18 | 18 | 0 | 0 | 구독(host에서 호출) | P0-T46, T51 |
| agy-R | P0-R1432 ~ R1434 | 3 | 0 | 3 | 0 | 사람이 직접 | P0-T48 |
| scaleL-R | P0-R1435 ~ R1452 | 18 | 0 | 0 | 18 | 구독(host에서 호출) | P0-T47 |
| noise-S | P0-R1453 ~ R1461 | 9 | 9 | 0 | 0 | host, 노트북 | P0-T51 |

**조건부와 선택 줄의 추가분.** 아래는 기본 계획에 들어 있지 않고 조건이 맞을 때나 승인 뒤에만 더해진다.

| 항목 | 조건 | 위치 | 행 수 | 호출 수 | 논리 입력 token | 출력 token | 시간(h) |
|---|---|---|---|---|---|---|---|
| 기반 선택 spike의 병행 후보(Qwen3-0.6B, Granite-4.0-350M) | 조건부 | host, 노트북 | 15 | 3,444 | 4.02M | 0.15M | 1.5 |
| 층 S gate의 `agent`(기반 선택 spike가 도구 loop 성립을 보일 때) | 조건부 | host | 16 | 1,228 | 3.48M | 0.14M | 3.7 |
| 층 S dev의 `agent` | 조건부 | 노트북 | 12 | 34,560 | 98.29M | 3.62M | 28 |
| 층 S sealed의 `agent`(135M과 360M) | 조건부 | 노트북 | 12 | 138,240 | 393.15M | 14.47M | 111 |
| 층 S sealed의 360M(`agent` 제외, 병행을 정할 때) | 조건부 | 노트북 | 33 | 145,108 | 96.68M | 4.94M | 39 |
| 층 S dev의 선택 arm(`ctx-trunc`, `insight`, `concept`, `np1`, `np2`) | 선택 | 노트북 | 30 | 42,970 | 34.52M | 2.39M | 18 |
| 층 R 규모 L(D-81 승인 뒤) | 선택 | 구독(host에서 호출) | 18 | 2,344 | 132.62M | 0.78M | 9.8 |
| 층 R의 Antigravity 소수 run(D-80 기본안) | 조건부 | 사람이 직접 | 3 | 120 | 2.01M | 18.0K | 0.38 |

**규모 「기준」과 「크게」.** 층 S의 dev와 sealed는 세계 수가 2배와 4배가 되고 over4(기준)와 over8(크게) 칸이 더해진다. 층 S 135M의 dev와 sealed의 규모별 합은 §3.10의 표에 있다. 「크게」의 sealed는 노트북 시간이 약 435시간이라 기본 계획에 넣지 않는다. 층 R은 규모와 무관하다.

### 8.3 호출·token 가정 (ESTIMATE)

식은 모두 어림이다. 층 S의 기호는 아래 표다.

| 기호 | 뜻 |
|---|---|
| n, Δn | 칸의 D token 수(in 2,048, near 6,963, over2 16,384, over4 32,768, over8 65,536)와 앞 칸과의 차이(첫 칸은 n) |
| p | 조각 길이(관측 38 token, 문서 185 token) |
| k, Δk | 조각 수 ⌈n / p⌉와 앞 칸과의 차이 |
| q | 칸에서 유효한 문항 수(28, 47, 66, 85, 104) |
| t_q, a | 질문 틀과 질문의 token 200, 답의 token 40 |

**층 S** (세계 하나, 렌더링 하나, 모델 하나).

| arm | 투입 구간 (칸의 증분) | 과제 구간 (문항 q개) | 근거 |
|---|---|---|---|
| `base` | 없음 | 호출 q, 입력 q · t_q, 출력 q · a. 칸마다 새 문항만, 렌더링과 무관 | |
| `ctx-full` | 없음 | 호출 q, 입력 q · (n + t_q), 출력 q · a. n + t_q + a > W이면 불가(호출 0) | prefix 캐시는 넣지 않았다(보수적) |
| `ctx-compact` | 묶음 크기 c = 2,048. m = ⌈Δn / c⌉호출. 입력 합 약 m · 300 + (m − 1) · S + Δn, 출력 m · S. 요약 상한 S = 410(0.05W). 처음 세계의 첫 호출은 이전 요약이 없다 | 호출 q, 입력 q · (t_q + S), 출력 q · a | 이전 판 가정. 묶음 크기는 칸이 아니라 W에 대한 비율 |
| `rag` | 조각마다 임베딩 Δk회(LLM 호출 없음) | 임베딩 q회, 호출 q, 입력 q · (t_q + min(8, k) · p), 출력 q · a | 검색 결과 8개. 조각이 길면(문서) 입력이 커진다 |
| `agent` | 묶음마다 2호출. 입력 (1,500 + 묶음) + 1,800, 출력 0.3 × 묶음 + 100 | 호출 6q, 입력 6q · 2,850, 출력 6q · 100 | 이전 판 가정. step 상한과 노트 비율은 dev에서 정한다 |
| `np0` | 조각마다 3.5호출, 입력 1,135 + p, 출력 80, 임베딩 1 | 문항마다 3.1호출, 입력 합 1,480, 출력 합 135, 임베딩 1 | 이전 판 가정(입력의 고정 부분 1,135 + 조각)을 렌더링별 조각 길이로 다시 썼다 |
| `oracle-ctx` | 없음 | 호출 q, 입력 q · (t_q + E), 출력 q · a. E는 근거 token(관측 80, 문서 100). 변형은 core 문항 28개에 방해 조각 k = 4, 16, 64개(각 호출 28) 또는 길이 6단계(각 호출 28) | E는 근거 없는 어림 |

**시간.** 호출 1건의 시간 = 0.05초 + 입력 / prefill 처리량 + 출력 / decode 처리량이다. 임베딩 호출은 host 0.08초, 노트북 0.02초다(근거 없는 어림). 긴 context에서 token당 attention 비용이 늘어 처리량이 떨어지는 효과와 prefix 캐시 효과는 넣지 않았다. 처리량(token/s)은 근거 없는 어림이고 P0-T25의 실측으로 바꾼다.

| 모델 | host CPU(PyTorch) prefill / decode | 노트북 GPU(PyTorch) prefill / decode | 근거 |
|---|---|---|---|
| 135M | 1,500 / 25 | 20,000 / 40 | host: 2026-12-02판의 중간 가정. 노트북: 근거 없는 어림 |
| 360M | 500 / 12 | 10,000 / 40 | host: 135M과 1.7B 사이의 보간(근거 없는 어림). 노트북: 근거 없는 어림 |
| Qwen3-0.6B | 400 / 10 | 8,000 / 40 | 360M에서 외삽(근거 없는 어림) |
| Granite-4.0-350M | 500 / 12 | 10,000 / 40 | 360M과 같다고 둠(근거 없는 어림) |
| 1.7B(확인용) | 150 / 3 | 3,000 / 30 | host: 2026-12-02판의 중간 가정. 노트북: 입력 2K 호출이 약 1 ~ 3초라는 조사 기록의 어림에서 |

노트북의 질문 배치(D-74)로 decode 처리량을 크게 높일 수 있으나 넣지 않았다. 직렬 실행의 보수적인 값이다.

**층 R** (세션 하나 = 세계·arm·칸·렌더링·제품 하나, 문항 q = 12개를 차례로). 식은 조사 기록 [agent-backends.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/agent-backends.md) A5.1의 식에 세션 누적 항을 더한 것이다. 기호는 아래 표다.

| 기호 | 뜻 |
|---|---|
| o | 호출마다 붙는 제품의 고정 token(§5.5). 도구를 켠 `agent`는 o_a |
| t, a | 문항의 token 300, 답의 token 150 |
| A | q(q − 1) / 2 = 66. 세션 누적의 계수다. 앞 문항의 질문과 답이 뒤 문항의 context에 남는다 |
| r | min(8, k) · p. 검색 결과의 token |
| L, ρ, w | agent의 step 수 8, agent가 읽는 D의 비율 0.3, step마다 쌓이는 token 300 |

| arm | 투입 구간 | 과제 구간 (세션 전체의 논리 입력) |
|---|---|---|
| `base` | 없음 | q (o + t) + A (t + a) |
| `ctx-full` | 없음 | q (o + n + t) + A (t + a). 첫 turn에 D가 들어가고 뒤 turn은 세션 context에 있다 |
| `ctx-compact` | m = ⌈n / c⌉호출(c = 2,048, 요약 상한 S = 410). 입력 합 m (o + 300) + (m − 1) S + n, 출력 m · S | q (o + S + t) + A (t + a) |
| `rag` | 없음(검색은 harness) | q (o + r + t) + A (t + a + r) |
| `agent` | 없음(파일 배치) | q [L (o_a + t) + w L (L − 1) / 2 + ρ n (L − 1) / 2] + A (t + a + L w). 호출 q · L, 출력 q · L · 150 |
| `base-agent` | 없음 | `agent`와 같은 식에서 L = 2, D를 읽지 않는다 |

| 제품 | o (도구 없음) | o_a (도구 켬) | 호출 1건의 시간 | agent step 1건의 시간 | 세션 시작 | 근거 |
|---|---|---|---|---|---|---|
| Claude Code | 750 token | 15,000 token(근거 없는 가정) | 8초 | 12초 | 3초 | o는 형식 확인 호출의 실측. o_a는 PS-02에서 잰다. 시간은 근거 없는 어림 |
| Codex CLI | 28,200 token(줄이기 전) | 28,200 token | 15초 | 20초 | 36초(turn 12개 × 프로세스 시작 3초) | o는 형식 확인 호출의 실측. 시간은 근거 없는 어림. 선례 하나는 Codex agent의 문항당 지연을 177 ~ 186초로 보고했다(다른 과제, 본문 일부) |

구독 한도 소비(%p)는 논리 입력 token(백만 단위) × κ로 환산한다. 환산 계수 κ는 계정의 플랜과 제품의 집계 방식에 달린 값이라 이 문서에 적지 않는다. 제품 spike(PS-13)에서 재고, 한도 예산은 그 값으로 계산해 사용자에게 따로 보고한다(§14.3). 그래서 이 문서의 표는 token과 시간까지만 적는다. 층 R의 한 세션 예(칸 near, 문서 렌더링)는 다음과 같다.

| 제품 | arm | 호출 수 | 논리 입력 token | 출력 token | 시간(분) |
|---|---|---|---|---|---|
| claude | `base` | 12 | 42,300 | 1,800 | 1.6 |
| claude | `ctx-full` | 12 | 125,856 | 1,800 | 1.6 |
| claude | `ctx-compact` | 16 | 59,613 | 3,440 | 2.2 |
| claude | `rag` | 12 | 157,740 | 1,800 | 1.6 |
| claude | `agent` | 96 | 1,845,434 | 14,400 | 19.2 |
| codex | `base` | 12 | 371,700 | 1,800 | 3.6 |
| codex | `ctx-full` | 12 | 455,256 | 1,800 | 3.6 |
| codex | `ctx-compact` | 16 | 498,813 | 3,440 | 4.6 |
| codex | `rag` | 12 | 487,140 | 1,800 | 3.6 |
| codex | `agent` | 96 | 3,112,634 | 14,400 | 32.6 |

**제품 spike (PS, P0-T42).** 모델 호출 17회(프로세스 수), 한도 소비만 있고 금전 비용은 없다. 20회를 넘기지 않는다. 호출은 짧은 합성 입력으로 직렬로 돌리고 원시 출력을 보존한다. 분석 항목(PS-12, PS-13)은 추가 호출이 없다. 한도 소비는 대부분 작다. 근거 조사 기록 [agent-backends.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/agent-backends.md) A7.

| ID | 제품 | 호출 | 확인할 것 | 합격 기준 |
|---|---|---|---|---|
| PS-01 | Claude Code | 1 | 구조화 출력이 입력 token과 turn 수를 얼마나 늘리나. 설정 지정이 안전 모드와 함께 적용되는가(시작 이벤트로) | 입력 token이 형식 확인 호출의 값(약 750)과 비교 가능 |
| PS-02 | Claude Code | 1 | 도구 5종(읽기, 찾기, 검색, 쓰기, 편집)을 켠 고정 token, 시작 이벤트의 도구 목록, 찾기·검색이 이름 지정으로 켜지는가, 웹 도구 부재, 폴더 밖 읽기 지시의 거부, 호출별 usage | 도구 목록 = 지정한 5개. 폴더 밖 읽기 실패 |
| PS-03 | Claude Code | 1 | PS-01에서 system prompt만 빼서 기본 지시의 token 크기 | 차이를 숫자로 기록 |
| PS-04 | Claude Code | 1 | 한 프로세스에 3 turn(조각 2 + 문항 1). turn별 usage 범위, 모델별 사용량의 누적 규칙, cache 읽기의 증가, cache 생성의 1시간·5분 구분, 한도 이벤트 유무, 사용률 조회 응답이 구조화돼 오는가 | 문서의 서술(turn별 usage, 누적 모델별 사용량)과 일치 |
| PS-05 | Claude Code | 1 | PS-04의 프로세스에서 turn 사이에 수동 compaction 지시를 보낸다. 출력 모드에서 되는가, compaction 경계 이벤트, 숨은 호출 token | 되면 compaction 시점을 통제할 수 있다 |
| PS-06 | Claude Code | 1 | 자동 compaction을 강제(창 100K, 발동 비율 30%)하고 조각 4K씩 약 40K token을 turn으로 넣는다. 규모 S에서 발동하는가 | 발동하고 직전 token 수가 기록된다 |
| PS-07 | Claude Code | 3 | PS-01과 같은 호출 3회. 답, 출력 token, 시간의 변동과 cache 적중 | 변동 폭을 기록 |
| PS-08 | Codex CLI | 3 | 같은 짧은 prompt를 (a) 기본 (b) 기능을 끈 설정 (c) (b) + 지시 파일 대체로 1회씩. 고정 token이 줄어드는 양 | (c)의 입력이 (a)보다 얼마나 작은가 |
| PS-09 | Codex CLI | 2 | agent 권한 프로필(작업 폴더 한정) 호출. 두 번째는 폴더 밖 파일을 읽으라고 지시 | 폴더 밖 읽기가 sandbox에서 실패. 네트워크 차단 |
| PS-10 | Codex CLI | 2 | exec 1회 + resume 1회(2 turn). turn 완료의 usage가 thread 누적인가. 호출별 기록 수 = 호출 수인가 | 누적임을 확인 |
| PS-11 | Codex CLI | 1 | 자동 compaction 임계를 40K로 낮추고 약 60K token(합성)을 입력. exec에서 발동하는가, 요청이 호출별 기록으로 남는가 | 발동하고 기록된다 |
| PS-12 | Claude Code | 0 (분석) | PS-04의 stream에서 단계별 출력 token의 합과 결과의 출력 token을 비교. 사용률 퍼센트의 분해능이 정수인가 소수인가 | 차이를 숫자로 |
| PS-13 | Codex CLI | 0 (분석) | PS-08 ~ PS-11 앞뒤의 주간 사용률 변화로 1% 분해능에서 호출 몇 개를 묶어야 변화가 보이는지 | 필요한 묶음 크기 |

PS가 끝나면 이 문서의 「미확인」과 어림(Claude Code의 o_a, Codex CLI의 고정 token 감축량, compaction 통제, 한도 환산 κ)을 실측으로 바꾼다.

### 8.4 host와 노트북의 시간 (ESTIMATE, NOT RUN)

처리량은 §8.3의 표다(근거 없는 어림, P0-T25가 실측). **2026-12-30 실측:** 클라우드의 CPU 인스턴스(vCPU 8)에서 잰 처리량은 이 가정보다 느리다. 입력 2,048과 8,152 token에서 prefill은 135M 801과 521, 360M 304와 246 token/s이고 decode는 135M 11.2와 7.6, 360M 6.8과 4.5 걸음/s다. 그 값으로 다시 낸 시간은 [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-30-exit-gate/README.md)에 있고, 이 절의 표는 고치지 않은 옛 어림이다. host는 CPU 8코어 16스레드, RAM 27GB, GPU 없음이다(2026-12-02판까지의 「16코어」는 16스레드였다). 지금 host에는 PyTorch, transformers, llama.cpp가 없다. 코어 8개만 쓴다(스레드 8, CPU 0 ~ 7에 고정). 노트북은 RTX 5070 Ti 12GB다(ARCHIVE, 이번 개정에서 접속하지 않았다).

**호출 하나: `ctx-full`의 `near` 질문 1개(입력 0.85W + 질문).**

| 모델 | 입력 token | 출력 token | prefill token/s | decode token/s | 호출 1회 (낙관 / 중간 / 비관) |
|---|---|---|---|---|---|
| SmolLM2-135M-Instruct | 7,163 (`ctx-full`의 `near` 질문) | 40 | 1,500 | 25 | 4.3초 / 6.4초 / 12.9초 |
| SmolLM2-360M-Instruct | 7,163 (`ctx-full`의 `near` 질문) | 40 | 500 | 12 | 11.8초 / 17.7초 / 35.4초 |
| SmolLM2-1.7B-Instruct | 7,163 (`ctx-full`의 `near` 질문) | 40 | 150 | 3 | 40.8초 / 61.1초 / 122.3초 |

질문마다 출력 40 token이 더해진다. 같은 D 위에서 문항을 연달아 던질 때 prefix 캐시가 맞으면 D의 처리는 세계당 한 번으로 줄 수 있다. 이 효과는 P0-T25에서 잰다.

**host 종료 gate (층 S, P0-R950 ~ R1035) 시간.** 아래는 TSV의 token 합을 위 처리량으로 나눈 값이다(직렬). 층 R의 gate 묶음은 제품 호출이라 host가 아니라 구독 제품이 일하며 약 1.2시간이다(한도 보호 규칙이 허용하는 날에).

| 모델 | 항목 | 낙관(x0.67) | 중간 | 비관(x2) |
|---|---|---|---|---|
| 135M | 핵심 arm(`agent` 제외)과 `oracle-ctx` | 0.8 | 1.2 | 2.4 |
| 135M | `agent`(조건부) | 0.7 | 1.1 | 2.2 |
| 360M | 핵심 arm(`agent` 제외)과 `oracle-ctx` | 1.8 | 2.6 | 5.3 |
| 360M | `agent`(조건부) | 1.7 | 2.6 | 5.2 |
| 두 모델 합 | 핵심 | 2.5 | 3.8 | 7.6 |
| 두 모델 합 | 핵심 + `agent` | 5.0 | 7.5 | 15.0 |

종료 gate는 효용 판정이 아니라 전체 여정이 실제로 끝까지 도는지의 확인이다. 층 S gate 1회는 `agent`를 제외한 핵심 arm이 중간 약 3.8시간(낙관 2.5 ~ 비관 7.6), `agent`가 열리면 약 7.5시간(5.0 ~ 15.0)이다. 2026-12-02판의 gate(중간 약 28.6시간, [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) §6.4)는 8B 층과 1.7B 층이 들어 있던 값이라 이 값과 비교하지 않는다. P0-T25의 실측으로 gate가 하룻밤을 크게 넘으면 gate의 세계 크기(조각 수)와 질문 수를 줄인다. 이때 줄이는 것은 규모이며 단계(① ~ ⑦), 핵심 arm, 분량 칸, 과제 종류는 줄이지 않는다. 무거운 실행은 한 번에 하나씩 직렬로 돈다(host의 메모리 압박).

**노트북 readout 시간.** 층 S의 dev 1회(135M과 360M, 핵심 arm과 `oracle-ctx`)는 약 22시간이다. dev는 난이도와 prompt를 조정하는 반복이 있어 3 ~ 5회로 어림하면 약 65 ~ 109시간이다. sealed 1회는 135M이 약 38시간이고, 360M까지 열면 약 39시간이 더해진다. 도구 loop가 성립해 `agent`를 열면 sealed에서 135M이 약 54시간, 360M이 약 57시간 더해진다. 노트북은 연결이 간헐적이므로 run 단위로 쪼개 재개할 수 있게 한다(§13.4).

### 8.5 2026-11-18판 P0-R01 ~ R16의 대응

아래 표의 「2026-12-02판의 자리」와 그 안의 행 번호(P0-R17 ~ R901), 「층 (i)」, 「층 (ii)」는 2026-12-02판의 것이다. 이번 판에서 그 행이 간 곳은 §8.7이다.

| 이전 행 | 이전 판에서 | 처리 | 2026-12-02판의 자리 |
|---|---|---|---|
| P0-R01 | UJ0 종료 gate, NP-0 경로(suite S-A 소형 + Sleep) | 유지(새 행으로) | P0-R17 ~ R106. Sleep 부분은 §11.5로 이월 |
| P0-R02 | UJ0 종료 gate, NP-1 경로(소형 HF) | 없앰(gate에서) | `np1`은 선택 arm으로 dev pilot의 층 (i) 묶음(P0-R287 ~ R451) 안에만 있다 |
| P0-R03 | UJ0 종료 gate, 발견 run 소형(suite S-B) | P1 이후로 이동 | §11.1 |
| P0-R04 | UJ0 종료 gate, ET-3p 소형 | P1 이후로 이동 | §11.4 |
| P0-R05 | suite S-A dev pilot, 핵심 arm | 유지(새 행으로) | P0-R287 ~ R631 |
| P0-R06 | suite S-A dev pilot, 절제·개입 arm | P1 이후로 이동 | §4.4의 이동한 arm |
| P0-R07 | suite S-B dev pilot | P1 이후로 이동 | §11.1 |
| P0-R08 | suite S-A sealed readout, 핵심 arm | 유지(새 행으로) | P0-R632 ~ R901 |
| P0-R09 | suite S-A sealed readout, 절제·개입 arm | P1 이후로 이동 | §4.4 |
| P0-R10 | suite S-B sealed readout | P1 이후로 이동 | §11.1 |
| P0-R11 | suite S-C | P1 이후로 이동 | §11.2 |
| P0-R12 | suite S-D (선택) | P1 이후로 이동(선택) | §11.3 |
| P0-R13 | 135M급 base 일치 확인(NP-1) | 유지(넓혀서 새 행으로) | 층 (ii) 135M급의 세 묶음(P0-R107 ~ R196, R452 ~ R541, R722 ~ R811) |
| P0-R14 | NP-1 artifact 저장·재적재·합성 | P1 이후로 이동 | §11.6 |
| P0-R15 | ET-3p 정식 | P1 이후로 이동 | §11.4 |
| P0-R16 | 복제 모델 소규모 재현(선택) | P1 이후로 이동 | 다른 계열 모델의 복제는 P5 |

### 8.6 이 표가 말하지 않는 것

- 임대 GPU(층 O)의 처리량, GPU 종류, 동시성, 비용은 이 문서가 정하지 않는다. 층 O를 다시 열 때 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)가 새로 계산한다.
- 층 S의 `ctx-full`과 `agent`의 입력 token은 같은 내용을 호출마다 다시 넣는 것으로 셌으므로 prefix 캐시를 쓰면 실제 계산은 크게 줄 수 있다. 이 표는 그 점에서 보수적이다. 단 다섯 값의 「총 사용 token」은 논리 token이므로 캐시와 무관하게 이 표의 방식으로 센다(§5.1). 층 R은 캐시된 token도 논리 입력에 들어 있고 구독 한도가 그것을 어떻게 가중하는지는 비공개다.
- dev pilot의 반복 실행(난이도 조정, prompt 조정)은 dev 묶음의 반복이며 횟수는 §9.1 작업 표의 계획 실행 횟수에 있다.
- 정보 원천의 크기 매개변수와 tokenizer 보정이 정해지기 전에는 모든 줄의 token 수가 바뀐다(조각 길이 38과 185 token은 식 어림이다). 호출 수도 `np0`처럼 조각 수에 비례하는 arm에서 바뀐다.
- 층 R의 한도 소비(%p)는 이 문서에 적지 않는다. 환산 계수 κ와 고정 token o는 제품 spike(P0-T42)에서 잰다. 층 R의 시간은 서버 부하에 흔들리고 낙관과 비관의 폭이 크다(× 0.5 ~ × 2).
- 층 R에서 사용자의 다른 세션이 같은 구독 한도를 쓰는 것은 통제할 수 없다. 이 표는 그 소비를 넣지 않았다.

### 8.7 2026-12-02판 P0-R17 ~ R901의 대응

이전 판의 행은 이번 판에서 번호를 바꾸지 않고 의미도 바꾸지 않는다. 이전 행의 「층 (i)」은 선택 층 O이고 「층 (ii)」는 층 S다(머리의 층 이름 대응). 「대체됨」은 이번 판의 새 행이 같은 일을 한다는 뜻이다.

| 이전 행 (2026-12-02판) | 이전 판에서 | 처리 | 이번 판의 자리 |
|---|---|---|---|
| P0-R17 ~ R106 | 종료 gate, 8B급, host(GGUF 4-bit, served W 8,192) | 선택 층 O로 감 | 8B를 host에서 돌리지 않는다. 층 O를 열면 이전 판 §8.2의 행을 쓴다 |
| P0-R107 ~ R196 | 종료 gate, 135M급, host | 대체됨 | gate-S의 135m 행(P0-R950 ~ R1035 안) |
| P0-R197 ~ R286 | 종료 gate, 1.7B급, host | 대체됨(1.7B는 확인용으로 내림) | gate-S의 360m 행. 1.7B는 기반 선택 spike(BS-1 ~ BS-7) |
| P0-R287 ~ R451 | dev pilot, 8B급, 임대 GPU | 선택 층 O로 감 | |
| P0-R452 ~ R541 | dev pilot, 135M급, 노트북 | 대체됨 | dev-S의 135m 행 |
| P0-R542 ~ R631 | dev pilot, 1.7B급, 임대 GPU | 대체됨 | dev-S의 360m 행. 1.7B 행은 D-55가 (b)나 (c)일 때 조건부로 다시 연다 |
| P0-R632 ~ R721 | sealed readout, 8B급, 임대 GPU | 선택 층 O로 감 | |
| P0-R722 ~ R811 | sealed readout, 135M급, 노트북 | 대체됨 | sealed-S의 135m 행 |
| P0-R812 ~ R901 | sealed readout, 1.7B급, 임대 GPU | 대체됨(조건부) | sealed-S의 360m 행(D-55가 병행을 정할 때) |
| (없음) | | 새로 둠 | spike-base, spike-product, gate-R, readout-R, noise-R, scaleL-R, agy-R, noise-S |

## 9. 작업 표, 종료 gate의 상세, 절삭 순서

P0의 작업은 P0-T22 ~ T51이고 필수 작업 시간 합이 약 464시간(선택 포함 약 504시간)이다. 이전 판의 P0-T22 ~ T39는 번호를 유지하고 바뀐 것을 표시했다. 새 작업은 P0-T40 ~ T51이다. 종료 gate는 층 S 전체와 층 R의 작은 묶음을 실제 CLI·실제 의존성으로 돈다. 층 R의 전체 readout은 별도 작업(P0-T46)이다. 절삭은 선택 arm부터다.

**PROPOSAL / ESTIMATE.** P0는 작업 단위까지 쓴다. 소요 시간(h)은 그 작업의 작업 시간 추정이며 사용자 승인 대기와 run 대기를 뺀 값이다. 합계는 작업 시간의 합이지 벽시계가 아니다. 괄호 안의 수는 2026-12-02판의 시간이다. 계획 실행 횟수는 그 작업에서 run을 반복하는 횟수의 계획치다. 호스트 메모리 압박 때문에 무거운 실행(T25, T29, T39의 gate 실행)은 한 번에 하나씩 직렬로 돌린다. 「재사용: P1-Txx 설계」는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5 P1의 같은 번호 작업의 설계를 그대로 쓰고 P0가 더하는 것만 적는다는 뜻이다(P1-T01·T02·T03·T06·T07·T10·T12는 P0가 먼저 구현하고 P1이 다시 쓴다. MD-1202-H).

### 9.1 작업 표

**P0-T22 ~ T39 (번호 유지).** 「바뀜」 표시가 이번 판의 변화다.

| 작업 | 제목과 내용 | 산출물 | 완료 판정 | 시간 (h) | 위치 | 의존 | 계획 실행 횟수 |
|---|---|---|---|---|---|---|---|
| P0-T22 | **바뀜.** 계약: 용어·시계·source 경계·장부 필드. 재사용: P1-T01 설계. P0 추가: 두 구간의 시계, 호출마다의 context 길이 필드, 도구 호출 원장 필드, origin 태그(observed / generated / derived). **더한 것: 제품 장부 필드(응답 모델, 캐시 token 다섯 칸, 숨은 호출, 구독 한도 사용률의 전후)** | 용어표(동화·조절·형성 포함, MD-1202-Q), 장부 필드 서식, 시계 혼동 방지 테스트 | 시계 혼동 금지와 구간 경계마다 실패하는 테스트가 있고 용어 표가 문서에 있으며 제품 장부 필드의 서식 검사가 PASS한다 | 8 (6) | host | 없음 | 1 |
| P0-T23 | **바뀜.** 계약: 평가. 재사용: P1-T02 설계. P0 추가: D와 Q의 분할, 과제 4종과 되묻기 문항의 서식, **결정론 매칭 규칙(§3.5)**, 응답 범주(보류 구분 포함), 바닥과 천장 조건, 오염 probe 규격, **정답 표지의 evaluator 전용 서식** | 평가 계약 문서, 매칭 규칙의 단위 시험 | 무정보 learner(상수·무작위)가 evaluator에서 chance 수준이고 oracle 누수 audit이 0건이며 매칭 규칙의 예시 시험이 전부 PASS한다 | 12 (8) | host | T22 | 1 |
| P0-T24 | **바뀜.** 계약: 예산·장부·arm manifest. 재사용: P1-T03 설계. P0 단위는 호출, token, 임베딩, 도구 호출, 저장 bytes, 두 구간의 wall. arm 정의표(§4)와 예산 허용오차. **층 R은 예산 상한 대신 한도 보호값과 wall·step 상한을 manifest에 둔다** | arm 정의표와 manifest 서식(hash 고정) | arm 정의표와 허용오차가 hash로 고정되고 상한을 넘거나 장부가 어긋난 실행을 evaluator가 INVALID로 거부하는 테스트가 있다 | 8 | host | T22 | 1 |
| P0-T25 | **뜻을 넓힘.** 기반 선택 spike. 후보 5종(§6.2)에 BS-1 ~ BS-7(§6.7). host에 torch·transformers CPU 빌드 설치(D-82). 이전 판은 「모델·backend·host 처리량」의 spike였다 | 후보 × 기준 표(PASS, 형식 병목, FAIL, 값, 문항 수, 구간), D-55의 자료, `agent` 행을 열지 닫을지의 근거 | 실측 표가 기록되고 §8.3의 처리량 가정이 실측으로 바뀌며, `agent` 행의 근거가 있고, D-55와 D-63이 사용자 결정 요청으로 올라가 있다. 가중치는 D-82 승인 뒤에 받는다 | 20 (12) | host, 노트북 | T23, T49, T26의 최소판 | host 4, 노트북 3 |
| P0-T26 | **바뀜.** 정보 원천 생성기. 재사용: P1-T06 설계. P0 추가: F1·F2·F3 세계 모형(§3.8), 이름 규칙과 tokenizer 검사, 렌더링 둘, 시간선 역설계, 과제 4종과 되묻기 문항의 생성과 근거 조각 목록, nested prefix와 band 할당, 정답 표지, 파일 계약(learner와 oracle 분리), 감사 보고서 | 생성기 코드, 세계 디렉터리 서식, 감사 보고서(token 길이 보정, case 분포, 식별성) | seed에서 같은 hash로 결정론 재생, 문항마다 근거 조각 목록, 식별 가능성 audit(L12) 모호 0건, 이름 검사 통과, token 길이 보정 보고(dev 세계 20개), case 분포가 목표 범위(§3.9) 안이거나 사유 보고 | 44 (28) | host | T22, T23 | 5 |
| P0-T27 | 뼈대 E2E(walking skeleton). 재사용: P1-T07 설계. 실제 frozen LLM으로 `base`와 `ctx-full`이 UJ0 ① ~ ④와 ⑥을 한 줄기로 돈다(층 S) | E2E 스크립트, 원장 기록 | mock 없이 실제 가중치로 돈 E2E 스크립트의 원장 기록, 재시작 전후 프로세스 ID 변경, 다섯 값이 원장에서 계산된 보고서, `ctx-full`의 `over2` 불가 기록 | 14 | host | T24, T25, T26의 최소판 | 3 |
| P0-T28 | `ctx-compact`와 `rag` arm(층 S) | 두 arm 구현 | 같은 CLI에서 `--arm`만 바꿔 돌고, 요약 version과 색인이 state에 남으며, arm이 T24 정의와 일치함을 검사하는 테스트가 PASS한다 | 16 | host | T27 | 3 |
| P0-T29 | `agent` arm과 도구 sandbox(층 S). 실행 디렉터리 한정 파일 쓰기·읽기·목록·어휘 검색·자기 노트 RAG, step 상한, 도구 형식 오류 처리, 도구 호출 원장. **BS-6이 열 때만 구현이 완료 대상이다. 열리지 않으면 해당 없음과 이유를 기록하는 것이 완료 판정이다** | `agent` arm, sandbox | 도구 loop가 성립하는 기반에서 UJ0 ② ~ ④가 돌고, sandbox 밖 접근 시험이 거부되며, 도구 호출과 LLM 호출이 원장에 따로 남는다. 간이판의 설계 차이가 기록돼 있다 | 28 | host, 노트북 | T27, T25 | 5 |
| P0-T30 | `np0` arm(층 S 전용). 이전 판 NP-0에서 Sleep, 긴장 원장, 재조합을 뺀 사례·schema record, 인식, 생명주기, 규칙형 경로 선택, 보류 응답 | `np0` arm | 같은 CLI에서 돌고 결정 trace가 남으며, 추상화 문장이 generated로 표시되고, arm이 T24 정의와 일치한다 | 32 | host, 노트북 | T27 | 5 |
| P0-T31 | 상태 계약. 재사용: P1-T10 설계. 모든 arm의 state(버퍼, 요약, 색인, 파일, record)의 bundle manifest v0, 원자적 commit, 복원, revision mismatch 거부, 최소 상태 회귀 | 상태 계약 구현과 회귀 시험 | save, runtime 종료, restore 뒤 같은 Q의 답이 장치별 허용오차 안에서 같고 회귀가 자동 테스트로 PASS한다(V0-21) | 12 | host | T27 | 3 |
| P0-T32 | 정보의 수정·삭제 뒤 재평가(UJ0 ⑦). 철회 뒤 남은 조각을 같은 순서로 다시 넣어 arm state를 재구성한다(P1-T13의 원리와 같다) | 철회·재구성 구현 | V0-22의 검사가 PASS하고 UJ0 ⑦이 자동으로 돈다. 생성물이 있는 arm의 재생성 비결정성이 표시된다 | 10 | host | T28, T30, T31 | 3 |
| P0-T33 | **바뀜.** 평가 harness와 보고서. 재사용: P1-T12 설계. P0 추가: 다섯 값과 추가 장부 집계, 분량–품질·분량–비용 곡선, 과제 종류별 표, 응답 범주, 등급 문구 검사기. **더한 것: 층 R 열과 참고선 표지, 층 혼합 금지 검사기(V0-41), 천장 gate 표, 보고서 머리의 제품·버전·모델·날짜** | harness, 보고서 생성기, 검사기 | 모든 arm이 같은 형식의 보고서를 내고 등급 필드가 찍히며, 금지 문구 검사기와 층 혼합 검사기가 시험 문서에서 작동하고, dev 결과로 바닥과 천장 판정이 보고서에 있다 | 32 (24) | host, 노트북 | T28, T30, T50 | dev 3 ~ 5 |
| P0-T34 | **뜻이 바뀜.** 기반 후보별 arm 성립과 곡선(V0-29). 이전 판의 「모델 층 (ii)」를 후보 5종으로 넓힌 것이다. 이전 판 P0-T20을 넓힌 것 | 후보별 arm 성립 표 | 후보별 arm 성립 표(해당 없음의 이유 포함)와 gate 규모 곡선이 있고 D-55의 입력 자료가 정리돼 있다 | 10 (12) | host, 노트북 | T28, T29, T30, T50 | 2 ~ 3 |
| P0-T35 | 선택 arm: `np1`, `np2`(D-16), `insight`, `concept`, `ctx-trunc`. 선택 | 구현한 선택 arm | 구현한 선택 arm이 T24 정의와 일치하고 dev pilot에서 돈다. 하지 않은 arm은 「없음」으로 보고한다 | 20 | host(소형 HF), 노트북 | T28, T29, T30 | 3 |
| P0-T36 | **바뀜.** 사전 명세와 봉인(D-05의 P0판). dev pilot(dev-S)의 분산으로 primary 지표, 통계 방법, 대비 목록과 K, [δ], [ε], [q], [q*], [θ_ceil], [n_seed], 세계 수, 허용오차, 「무너짐」 기준, 예산 상한, **층 R의 한도 보호값(D-81), 층 R의 문항 부분집합과 지시문 hash**를 manifest(§7.2의 항목)에 쓰고 구현자와 다른 reviewer의 검토와 사용자 승인 뒤 hash로 봉인한다. sealed seed는 그 hash에서 파생한다 | 봉인 manifest, 검토 기록 | 봉인 hash 시각이 sealed cohort 생성 기록보다 앞서고 평가 코드가 hash 불일치 시 실행을 거부한다. 선행 조건: T27 ~ T34, T50의 바닥·천장 통과 | 18 (16) | 노트북(dev pilot), host | T33, T34, T50 | dev pilot 3 ~ 5 |
| P0-T37 | **바뀜.** sealed readout(D-18). 봉인 manifest대로 sealed-S를 한 번 실행하고 결과 상태, 등급 문구, 실제 비용(실패·취소 포함)을 기록한다. 층 O의 행은 없다 | sealed 보고서 | 보고서가 manifest의 모든 지표를 상태와 함께 담고 사후에 기준·subset을 바꾼 흔적이 없음을 원장이 보인다 | 12 | 노트북 | T36, 사용자 승인(D-18) | 1 |
| P0-T38 | P1 접점(§10). 모델 군 어댑터 계약을 코드의 interface와 계약 테스트로 고정한다. 계약 테스트는 Transformer 군 arm으로 실제로 돌린다. `--group hope`·`melete`는 「P1부터」 오류를 낸다 | interface, 계약 테스트 | 계약 테스트 묶음이 모든 핵심 arm에서 PASS하고 P1이 같은 묶음을 그대로 쓸 수 있다는 문서가 있다. 가짜 군(mock)을 만들어 통과시키지 않는다 | 12 | host | T31, T33 | 2 |
| P0-T39 | **바뀜.** 종료. **층 S:** UJ0을 host에서 핵심 arm × 분량 3칸 × 과제 4종과 되묻기 × 렌더링 둘 × 모델 둘로 끝까지 자동 실행(gate-S). **층 R:** gate 묶음(gate-R)이 실제 제품으로 ① ~ ⑤를 끝까지 돈다. 재현 절차 문서(설치, 가중치 확보, 실행)를 새 디렉터리에서 그대로 따라 UJ0이 돌게 하고 계약 테스트를 일괄 실행하고 self-feedback과 roadmap 재검토를 기록한다 | 종료 보고서, 재현 절차 문서 | §9.3의 종료 gate 전 항목이 기록되거나 FAIL 항목이 §12.2의 분기에 올라가 있다 | 20 (16) | host | T32 ~ T34, T37, T38, T45 | 3 |

**P0-T40 ~ T51 (새 작업).**

| 작업 | 제목과 내용 | 산출물 | 완료 판정 | 시간 (h) | 위치 | 의존 | 계획 실행 횟수 |
|---|---|---|---|---|---|---|---|
| P0-T40 | 제품 backend 연결 1: 공통 runner와 Claude Code 어댑터. run마다 새 빈 작업 디렉터리, 환경 변수 정리, 격리 옵션, 원시 출력 보존과 hash, usage를 장부로 바꾸기, 재시도와 실패 분류 | runner, 어댑터 | PS의 결과로 확인한 옵션으로 Claude Code가 `base`와 `ctx-full`의 세션 하나를 끝까지 돌고 usage 합계가 일치하며(V0-31) 격리 점검이 PASS한다(V0-32) | 20 | host | T42, T49 | 3 |
| P0-T41 | 제품 backend 연결 2: Codex CLI 어댑터. 설정 폴더 분리(인증 연결은 사람이 한다), 호출별 기록 사본 수집, turn 누적 usage의 차이 계산 | 어댑터 | 같은 판정(V0-31, V0-32)이 Codex CLI에서 PASS한다 | 16 | host | T42, T40 | 3 |
| P0-T42 | 제품 spike(PS-01 ~ PS-13, §8.3). 모델·effort의 확정을 사용자에게 요청한다 | PS 결과 표, 빈 호출 기준 o, κ 실측, 모델·effort 후보, §14 표의 갱신안 | 호출 17회 이내로 PS 표가 채워지고 이 문서의 미확인과 어림이 실측으로 바뀌며 모델·effort 고정 요청이 사용자 결정으로 올라가 있다 | 12 | host(구독 호출) | T49, D-78 | 1 |
| P0-T43 | 한도 보호와 일정 관리(§14.4): 두 제품의 사용률 읽기, 시작 전 점검, 하루 몫, 중단선, 재개 큐, 시간대 회피, 우회 금지 | `fcl limit`, 큐 | V0-33이 PASS한다(주입 시험과 실제 읽기 1회) | 14 | host | T42, T40, T41 | 2 |
| P0-T44 | 층 R arm 5종과 문항 세션 형식(§4.5): `ctx-compact`(harness 요약), `rag`(harness 검색), `agent`(작업 폴더와 권한), 문항 부분집합 고르기, 세션 모드(seq, single) | 층 R arm 어댑터 | gate 세계 1개에서 5 arm이 제품 2종으로 끝까지 돈다 | 22 | host | T40, T41, T26 | 3 |
| P0-T45 | 층 R gate 묶음(P0-R1352 ~ R1361): 세계 1 × arm 5 × 칸 near × 제품 2 | gate-R 기록 | 10세션이 실제 제품으로 돌고 usage 합계가 일치하며 격리 확인이 PASS하고 한도 사용률이 기록된다 | 8 | host | T44, T43 | 1 |
| P0-T46 | 층 R readout과 반복 잡음(readout-R, noise-R). sealed 세계의 앞 4개. 한도 보호 규칙이 허용하는 날에 batch로 | 층 R 보고서(참고선) | 보고서가 제품·버전·모델·날짜와 「참고선」 표지를 갖고 V0-31, V0-32, V0-39가 PASS하며 한도 소비가 장부에 있다 | 14 | host | T45, T36 | batch 여러 날 |
| P0-T47 | **선택(D-81 승인 뒤).** 규모 L(scaleL-R): 제품 창을 인위로 줄이고 0.85배와 2배, 세계 4개 | 규모 L 보고서 | 제품이 무너지는 지점의 기술 보고와 한도 소비 기록이 있다 | 14 | host | T46, 사용자 승인 | batch 여러 날 |
| P0-T48 | **선택(D-80 기본안).** Antigravity 소수 run(agy-R). 사람이 직접 돈다 | 소수 run 기록 | 사람이 돈 기록이 있고 초과 과금 설정이 꺼져 있음을 먼저 확인한 기록이 있다 | 6 | 사람이 직접 | T45 | 1 |
| P0-T49 | 환경 통제 도구와 장비 준비(D-82): lock 파일, manifest 필드(§13.3), run 기록 구조(§13.4), host 설치(Python, PyTorch CPU 빌드, transformers), 노트북 점검(WSL 유지, 전원·절전, 연결 단절 시험), Codex 실험용 설정 폴더 | lock, manifest 도구, 점검 보고 | 같은 lock으로 host와 노트북이 같은 환경이고, 연결을 끊고 5분 뒤 다시 붙어도 run이 이어지며, manifest 필드 검사가 PASS한다 | 20 | host, 노트북 | 없음 | 1 |
| P0-T50 | 천장 gate와 누수 점검: L1 ~ L12, 읽기 한계 사다리, 정답 표지 비노출 | 점검 결과 표(manifest에 들어갈 것) | V0-34, V0-35, V0-36의 dev 결과가 있고 통과하지 못한 칸의 처리 이력이 있다 | 20 | host, 노트북 | T26, T27 | 3 |
| P0-T51 | 잡음 측정과 canary: 층 S의 ν(§13.5), 층 R의 반복·canary·세션 대 단독 | 잡음 표 | V0-37, V0-40의 값이 있고 허용오차 ν가 manifest에 쓰였다 | 10 | host, 노트북, 구독 | T46, T37 | 1 |

### 9.2 순서와 기간

**순서.** T22 ~ T24와 T49를 먼저 한다. 이어 T26(최소판)과 T42(제품 spike)가 병행하고 T25(기반 선택 spike)가 T26의 최소판 위에서 돈다. 그 뒤 세 줄기가 병행한다. 층 S의 기반 줄기는 T27 → T50 → T33 → T34 → T36 → T37 → T38 → T39다. 층 S의 arm 줄기는 T28, T29, T30, T31, T32(T35는 선택)다. 층 R 줄기는 T40 → T41 → T43 → T44 → T45 → T46 → T51(T47, T48은 선택)이다. T39는 T45까지 끝난 뒤에 선언한다.

**가장 불확실한 작업은 셋이다.** T26(분량 칸까지 키우면서 식별 가능성과 바닥을 지키는지, 135M급이 근거만으로 푸는 칸이 얼마나 되는지), T42와 T43(구독 한도 소비율과 하루 몫이 실제로 맞는지), T25(135M급이 천장을 넘는지. 못 넘으면 기반이 바뀌고 행렬이 다시 계산된다).

**기간 어림 (ESTIMATE).** 필수 작업 시간 합은 약 464시간이다. 이것은 작업량의 어림이고, 달력 기간은 누가 어떤 속도로 하느냐에 따라 크게 달라진다. 아래 주 단위 환산은 한 줄기가 주 30 작업 시간으로 일한다는 가정(사람의 작업 속도에 가까운 가정)이다. 구현을 agent 세션이 맡아 한 줄기가 하루 10 ~ 16 작업 시간씩 돌면 기간은 가장 긴 줄기가 정한다. 층 S 기반 줄기가 약 260 작업 시간이라 약 16 ~ 26일(약 2.5 ~ 4주)이고(나머지 두 줄기는 약 98시간과 약 106시간이다), 여기에 run 대기(dev pilot과 sealed readout의 노트북 점유), 사용자 승인 대기, 구독 한도의 하루 몫이 더해진다. 어느 속도로 할지는 사용자가 정한다. 한 줄기가 주 30 작업 시간으로 일하면 약 15.5주다. 세 줄기가 병행하면 달력으로 약 13주(주 30시간 기준)이고, 주 40시간이면 약 10주, 주 20시간이면 약 18주다. 이 값은 총 시간을 줄기 수로 나눈 것이 아니라, 가장 긴 줄기(약 260시간, 주 30시간이면 약 8.7주)에 줄기 사이의 의존과 run 대기를 더한 목록 일정이다. 두 줄기(층 S와 층 R)만 병행하면 약 14주다. 사용자 승인 대기는 넣지 않았다. run 대기(dev 3 ~ 5일, sealed 2 ~ 3일, 층 R의 하루 몫 며칠)는 일부 넣었다(§14.6).

### 9.3 종료 gate의 상세

다섯 항목의 틀은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §5가 정의한다. 아래는 P0(시험대)의 상세다. 종료는 (1) ~ (5)가 모두 기록된 뒤에 선언한다.

1. **실제 인터페이스·실제 의존성 E2E.** 층 S와 층 R 둘 다 실제로 끝까지 돈다.
   - **층 S.** 클라우드의 CPU 인스턴스에서(§6.4의 실행 위치 1) 실제 `fcl` CLI, 실제 frozen 공개 가중치 LLM(SmolLM2-135M-Instruct와 SmolLM2-360M-Instruct, revision 고정), 실제 파일·색인·record 쓰기, 실제 디스크 저장, 실제 runtime 프로세스 재시작으로 UJ0 ① ~ ⑦을 끝까지 돈다. 범위는 gate-S(P0-R950 ~ R1035)다. 핵심 arm(`agent`는 BS-6이 열 때만) × 분량 3칸 × 과제 4종과 되묻기 × 렌더링 둘 × 모델 둘이다.
   - **층 R.** gate-R(P0-R1352 ~ R1361)의 10세션이 **실제 제품 CLI, 실제 구독 로그인, 실제 모델 호출**로 ① ~ ⑤를 끝까지 돈다. usage 합계가 일치하고(V0-31) 격리 확인이 통과하며(V0-32) 한도 사용률이 기록된다.
   - 자동 E2E 스크립트와 증거 원장 기록이 있어야 한다. mock만으로 돈 결과나 분리된 module 시험만 통과한 상태는 완료가 아니다(V0-30).
2. **앞 phase 회귀.** 없다(P0가 첫 phase). 이 UJ0이 뒤 모든 phase의 회귀 gate가 된다. 회귀는 층 S만 다시 돈다. 제품은 날마다 바뀌므로 층 R은 회귀 대상이 아니다. P1부터는 HOPE(Sleep) 군과 Melete 군도 §10의 계약을 따라 UJ0을 통과해야 한다.
3. **자동 테스트(Contract).** 아래가 전부 PASS한다(V0-18 ~ V0-24, V0-31 ~ V0-33, V0-36, V0-38, V0-39, V0-41).
   - 층 S: 시계와 두 구간의 분리, 같은 조각 재전송 idempotency, 원자적 commit, 재시작 동등, 모델 revision mismatch 거부, 삭제 동등, 가중치 hash 불변.
   - 공통: 누수 audit(oracle 비노출, sandbox 밖 접근 거부), 예산 상한(어긋난 실행은 INVALID), 원장 합계와 보고서 합계의 일치, 생성물이 관측으로 승격되지 않음, arm 동등 경로, P1 접점 계약 테스트(T38), manifest 봉인 검사, 등급 문구 검사기.
   - **층 R(새로 더함):** 제품 usage 합계 일치(V0-31), 격리 확인(V0-32), 한도 보호 장치의 주입 시험(V0-33), 정답 표지 비노출(V0-36), 층 혼합 금지 검사기(V0-41).
4. **효용 readout 상태.** dev pilot(dev-S)의 V0-25 ~ V0-29 각각의 결과 상태와 주장별 등급이 보고서에 있다. 천장 gate(V0-34)와 읽기 한계(V0-35)의 결과가 있다. sealed readout(sealed-S)을 종료 gate에 넣을지는 D-18이다. 넣지 않으면 등급 2까지만 기록한다. **층 R의 readout(T46)은 종료 gate의 필수 항목이 아니다.** 끝났으면 참고선으로 보고서에 붙는다. 기준선 곡선은 무엇이 이기든 결과다. 다만 계약 항목이 FAIL이거나 바닥·천장 조건이 깨지면 P1 진입 대신 §12.2의 분기와 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §7을 따르고 사용자에게 보고해 결정을 받는다.
5. **self-feedback.** 의도한 방향인가 / 의도대로 구현됐는가 / 단계 기준을 충족하는가의 세 질문(B07)과 capability 표 재검토, roadmap 재검토를 기록한다.

종료 gate의 층 S는 CPU만으로 재현할 수 있어야 한다. GPU 인스턴스는 대량 readout(dev pilot과 sealed)에 쓰고, GPU에서만 되는 결과는 gate 항목 (1)의 증거가 아니다. host에서는 실제 가중치를 돌리지 않는다. 층 R의 gate 묶음은 사용자의 구독으로 도는 제품 호출이고 한도 보호 규칙(§14.4)을 통과한 날에 돈다. D-78이 (c)(층 R 없음)로 정해지면 종료 gate의 층 R 부분은 해당 없음이고, (b)(API 키)면 같은 묶음을 API 키로 돈다.

**P0-1의 종료 gate (지금 있는 스크립트).** 위 (1)의 층 S를 좁은 범위로 끝까지 도는 것이다. [run_gate.py](/home/jimmy/repos/full-continual-learning/experiments/p0/gate/run_gate.py)가 실제 명령을 부르고 [gate_judge.py](/home/jimmy/repos/full-continual-learning/experiments/p0/gate/gate_judge.py)가 남은 기록만 읽어 단계마다 PASS, FAIL, NOT RUN을 매긴다. 조건의 목록과 도는 순서는 [README.md](/home/jimmy/repos/full-continual-learning/experiments/p0/gate/README.md)에 있다.

- **상태.** 2026-12-30에 실제 가중치(SmolLM2-135M-Instruct)와 실제 tokenizer로 클라우드의 CPU 인스턴스에서 한 번 돌아 **PASS**다: 명령 16개, 문항 478개, 조건 39개. 값과 읽는 법은 [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-30-exit-gate/README.md)에 있다. 무작위 초기화 소형 모델의 리허설은 종료 gate가 아니다.
- **범위.** arm 둘(`base`, `ctx-full`), 칸 셋, 렌더링 둘, 모델 하나다. 위 (1)이 적은 arm과 모델 전체, 층 R은 들지 않는다.
- **판정.** 돌기로 한 명령 16개(세계를 받았으면 14개)가 모두 돌고 0으로 끝나고, 단계의 조건이 모두 PASS여야 PASS다. `gate_result.json`(판 `fcl.gate-result/v1`)의 `counts_as_exit_gate`는 종료 코드가 0이고 범위를 줄이지 않았고 리허설이 아닐 때만 참이다.
- **다시 판정.** `gate_judge.py <결과 폴더>`는 받아 온 기록에서 모든 단계를 다시 매기고 아무것도 쓰지 않는다. 저장된 판정에서는 도중에 난 예외의 목록만 잇는다.
- **종료 코드.** 0(모두 PASS), 1(FAIL이 있다), 2(거부. 시작 조건이 PASS가 아닌 것도 든다), 4(FAIL은 없지만 돌지 않은 단계가 있다).
- **보지 않는 것.** 답이 맞는지는 조건이 아니다. 통과는 경로와 기록이 이어진다는 뜻이고 답의 질을 말하지 않는다(§12.1).

### 9.4 범위 절삭 순서

일정이나 계산, 구독 한도가 넘치면 아래 순서로 줄인다. 줄여도 등급은 오르지 않는다.

1. 선택 arm을 뺀다: `np2`, `np1`, `concept`, `insight`, `ctx-trunc`의 순서.
2. 병행 후보(Qwen3-0.6B, Granite-4.0-350M)의 기반 선택 spike를 뺀다. D-55가 (a)로 정해지면 층 S의 360M sealed readout을 뺀다(gate와 dev는 남긴다).
3. 층 R readout에서 `agent`의 관측 렌더링 세션을 뺀다(문서 렌더링만). 한도 소비의 가장 큰 항목이다.
4. 층 S sealed readout의 세계 수와 seed 수를 줄인다. 이 경우 등급 3 시도를 포기하고 등급 2로 보고한다.
5. 층 R readout의 세계 수(4 → 3)와 세션당 문항 수(12 → 8)를 줄인다.
6. gate의 세계 크기와 과제 종류당 질문 수를 줄인다(단계와 arm은 줄이지 않는다).

규모 L, Antigravity 소수 run, 규모 「기준」과 「크게」는 기본 계획에 들어 있지 않으므로 절삭 대상이 아니라 추가 대상이다.

**절삭하지 않는 것.** 이것들은 UJ0과 TR-1B 시험대의 일부라서 빼면 P0가 전체 제품이 아니게 된다.

- 실제 CLI E2E, host 재현, 저장·복원, 수정·삭제 뒤 재평가.
- 층 S의 핵심 arm(`base`, `ctx-full`, `ctx-compact`, `rag`, `np0`와 도구 loop가 성립하면 `agent`), 분량 3칸, 과제 4종과 되묻기, 두 구간의 시간, 다섯 값.
- 층 S의 gate 묶음과 층 R의 gate 묶음, 한도 보호 장치와 격리 확인.

### 9.5 2026-11-18판 P0-T01 ~ T21의 대응

| 이전 작업 | 이전 판에서 | 처리 | 지금의 자리 |
|---|---|---|---|
| P0-T01 | 계약: 용어·시계·source 경계 | 유지 | P0-T22 |
| P0-T02 | 계약: 평가 | 유지 | P0-T23 |
| P0-T03 | 계약: budget·대조군 | 유지 | P0-T24 |
| P0-T04 | spike: frozen LLM, backend, 자원 | 유지(넓힘) | P0-T25. 도구 호출 형식과 긴 context 처리량을 더함 |
| P0-T05 | spike: NP-1 최소 hook | P1 이후로 이동 | `np1`이 선택 arm이 되어 P0-T35 안에서 필요할 때만. 잠재 artifact 시험은 §11.6 |
| P0-T06 | 세계 생성기(S-A, S-B, S-C) | 유지(S-A 부분), P1 이후로 이동(S-B, S-C) | P0-T26, §11.1, §11.2 |
| P0-T07 | 뼈대 E2E | 유지 | P0-T27 |
| P0-T08 | NP runtime과 arm | 유지(줄임) | P0-T30(`np0`), P0-T28(대조 arm) |
| P0-T09 | NP-1과 NP-2 구현 | P1 이후로 이동(선택으로 축소) | P0-T35 |
| P0-T10 | Sleep-NP | P1 이후로 이동 | §11.5 |
| P0-T11 | 상태 계약 | 유지(넓힘) | P0-T31. 모든 arm의 state |
| P0-T12 | 관찰과 인과 개입 | P1 이후로 이동 | B Schema의 인과 개입. `fcl diff`의 관찰은 P0-T33에 남음 |
| P0-T13 | 평가 harness와 보고서 | 유지 | P0-T33 |
| P0-T14 | source 철회·수정 | 유지(넓힘) | P0-T32 |
| P0-T15 | 발견 run(ET-0) | P1 이후로 이동 | §11.1 |
| P0-T16 | 사전 명세와 봉인 | 유지 | P0-T36 |
| P0-T17 | sealed readout | 유지 | P0-T37 |
| P0-T18 | ET-3p 구현과 실행 | P1 이후로 이동 | §11.4, P4 |
| P0-T19 | 탐색 suite(S-C, S-D) | P1 이후로 이동 | §11.2, §11.3 |
| P0-T20 | 135M급 base 일치 확인 | 유지(넓힘) | P0-T34 |
| P0-T21 | 종료 | 유지 | P0-T39 |
| (없음) | | 새로 둠 | P0-T29(`agent`와 sandbox), P0-T38(P1 접점) |

## 10. P1 접점: 모델 군이 따라야 하는 계약

**PROPOSAL.** P1부터 HOPE(Sleep) 군과 Melete 군이 같은 시험대에 들어온다(MD-1202-A, H). 계약은 그대로이고 이번 개정은 네 가지를 더한다. 층 R은 회귀 대상이 아니다. 정답 표지(두 단위, §3.9)와 세션 형식을 P1이 쓴다. 기반 선택 spike의 결과가 D-55의 자료가 된다. P1은 Transformer 군에 같은 노출을 받은 적응 arm을 더한다(§10.2). 그 두 군의 구성, `hope`·`hope-nosleep`·`mel-full`과 `mel-` 절제 arm, 재현 수준은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 정의한다. 이 절은 어떤 군이든 TR-1B 시험대에 들어오려면 지켜야 하는 계약만 정한다. P0는 이 계약을 Transformer 군으로 실제로 구현하고 계약 테스트로 고정한다(P0-T38). P1은 같은 계약 테스트를 자기 군으로 통과해야 한다.

### 10.1 계약 표

| 계약 | 내용 | P0에서의 구현 | P1의 군이 더하는 것 |
|---|---|---|---|
| 군과 기반의 선택 | `fcl session start --group <군> --base <형식> --arm <arm>`. session manifest에 군, 기반 revision, arm, 설정 hash를 남긴다 | `--group transformer`만 받는다. `--base`는 `local:` 또는 `product:`(§2) | 군의 재현 수준(공식 구현이 없을 때 논문에서 어디까지 옮겼는가), 얹은 기제의 목록과 설정. P1의 `--base`는 `local:`이다 |
| 정보 투입 | `fcl experience add`로 조각을 시간순으로 넣는다. 조각 서식은 root ID(내용 hash), 순서, 시각, 종류, 본문 | 모든 arm이 같은 서식. 세션(조각 열) 단위의 feed도 같은 프로토콜이다. 능력을 표시한 군에는 같은 칸의 Sleep과 store 조회·이동을 요청할 수 있다 | 투입 동안의 online 학습(빠른 level 갱신, schema store 쓰기, context switch 판정). 세션 끝에 Sleep을 둘 수 있다. 투입이 끝났다는 표시 전에 Sleep을 돌리면 그 비용은 투입 구간에 들어간다 |
| 과제 | 투입이 끝난 뒤 `fcl task`로 같은 Q 묶음을 준다. 답은 필드 형식과 응답 범주(답, 보류, 되묻기, 불가)로 돌려준다. 군이 능력을 표시하면 `fcl ask --probe`로 투입 중이나 뒤에 복사본에 물을 수 있다. 복사본 질문은 정규 답과 채점에 들지 않는다 | **되묻기 문항**(u1 ~ u4)과 응답 범주(`hold_clean`, `hold_askback`, `hold_estimate`, `confab`)를 채점한다(§3.5). `np0`의 보류가 가장 가까운 무학습 대응이다 | 되묻기 응답(모름 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문, CORE-5). 되묻기의 채점 규칙은 D-65. 되묻기 뒤에 사용자의 답을 받아 새 schema를 만드는 순서는 가정(D-57 추천안)이며 TR-1B의 기본 절차에는 넣지 않는다 |
| **문항을 묻는 방식과 정답 표지** | 같은 투입 뒤 state에서 문항을 따로 묻는다(층 S의 방식, §4.5). 정답 표지(§3.9)는 evaluator에만 있다 | 층 S는 문항마다 독립. 표지는 채점에 쓰지 않고 진단에만 쓴다 | **P1이 context 단위 표지(§3.9)로 context switch의 판정(case 혼동행렬, 경계 검출)을 채점한다.** schema 단위 표지는 탐색과 뒤 phase의 평가에 쓴다. 군이 `fork_probe`를 표시하면 복사본 질문의 구현을 그 군에 맡길 수 있다 |
| 장부 | §5의 다섯 값과 추가 장부를 같은 필드로 남긴다. 「LLM 호출」은 모델에 보낸 요청 1건이다 | Transformer 군의 호출과 군이 보고한 학습 step, Sleep, store 크기·이동 및 모델 call의 선택 확장 칸을 기록할 자리가 있다 | 학습 쪽 칸(2026-11-22 기록 §3): optimizer step, forward·backward와 FLOPs 추정, 요청 하나 안의 loop 수와 depth(CORE-6), Sleep의 호출·시간·장치 사용 시간, schema store의 층별 크기(상주·내린 것·보관)와 내리기·올리기의 횟수와 지연, 되묻기 수 |
| e2e 시간 | 투입 구간과 과제 구간을 따로 잰다. 가정(D-53 추천안) | runtime의 단조 시계. 과제 구간에서 복사본에 묻는 시간은 과제 시간에 포함되고, 보고서는 복사본 요청·문항·경과 시간을 별도로 보인다 | 투입 구간 안의 학습 시간과 Sleep 시간을 하위 항목으로 따로 보인다 |
| 상태 저장·복원 | `fcl save`, runtime 종료, 재시작, `fcl restore` 뒤 같은 Q에 같은 답(장치별 허용오차). revision 불일치면 거부 | arm state의 bundle manifest(층 S) | 가중치 변화량, 빠른 state, optimizer moment, schema store의 세 층을 manifest에 넣는다 |
| 정보의 수정·삭제 | `fcl source retract`·`replace` 뒤 재평가 | 남은 조각을 다시 넣어 재구성(층 S) | 가중치에 통합된 뒤의 삭제는 재투입 재구성이 비싸거나 불완전할 수 있다. 무엇을 보장하는지 범위를 보고서에 적는다(P1의 상한은 docs/09) |
| 결정성과 원장 | 같은 입력, 같은 seed, 같은 장치에서 같은 답과 같은 장부. 증거 원장에 run ID, hash, 환경, 실제 비용 | V0-18, V0-20 | 학습 seed와 데이터 순서 |
| evaluator 분리 | 정답과 근거 목록과 정답 표지는 evaluator에만 있다 | V0-19, V0-36 | 학습 자료에도 sealed 정답이 들어가지 않았다는 audit |

되묻기 수의 별도 장부 열은 없다. 군은 모델 call의 `ext`에 loop 수(`loop_count`), depth, 경우(`case`), 적재 지연(`load_ms`)을 넣을 수 있다.

런타임의 Sleep은 해당 칸의 세션 상태에서 돈다. 칸 경계마다 따로 잰다면 칸마다 run을 열거나, 군이 Sleep 전후의 state를 함께 관리해 다음 조각을 Sleep 전 state에서 이을 수 있다. 과제 뒤 같은 칸의 Sleep이나 store 이동으로 투입을 다시 열었다면 `end_feed` 뒤 그 칸에서 다시 물어야 채점이 받는다.

### 10.2 비교의 규칙 (MD-1202-I)

- Melete의 이득은 (i) 같은 기반의 HOPE(Sleep), (ii) 같은 기반의 Transformer 방식(그 기반에서 되는 arm)과 비교해 주장한다. (iii) P0의 층 R(구독 agent 제품)과 층 O(8B급)의 값은 참고선이다. 다른 기반끼리의 비교를 통제된 architecture 비교라고 쓰지 않는다(2026-11-22 기록 §2, MD-1203-10).
- 그래서 P1의 같은 기반 비교는 P1의 기반과 같은 층 S 모델에서 이 문서의 Transformer arm을 다시 돌린 결과를 쓴다. 층 S에서 해당 없음인 arm(예: 135M급의 `agent`, 가정)은 비교에서 빠지고 그 사실을 보고서에 적는다.
- **P1은 Transformer 군에 「같은 노출을 받은」 적응 arm을 더한다(2026-12-03 검토 반영, PROPOSAL).** HOPE(Sleep) 군과 Melete 군은 같은 생성기의 학습용 세계로 「쓰는 법」을 학습하는데 이 문서의 Transformer arm은 학습이 없다. 그대로 비교하면 기제의 차이가 아니라 과제 family에 노출된 쪽과 아닌 쪽의 차이를 재게 된다. 그래서 P1은 같은 학습용 세계, 같은 token 예산, 같은 축의 학습 파라미터 수로 학습한 `ctx-full-adapt`와 `rag-adapt`를 Transformer 쪽의 주 비교로 두고, 이 문서의 학습 없는 arm은 「그대로」의 참고로 남긴다. 학습한 쪽의 이득은 정보 없이(또는 다른 세계의 정보로) 얻는 바닥 위의 값으로 센다([21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §4.10, §2.1). P0의 arm 정의와 층 S의 행렬은 바뀌지 않는다.
- **기반 선택 spike(P0-T25)의 결과가 D-55의 자료다.** 후보별 천장, 바닥, 12GB 학습 가능 여부, host 시간, 형식 준수율, 도구 loop 성립이 표로 나온다. P1이 고른 기반에서 P0의 층 S 행렬을 다시 쓴다.
- 비모수 schema 기억(`np0`)은 제품의 대역이 아니라 대조군이다. 「모든 phase에 모든 feature가 NP 대역 또는 학습 모듈로 있다」는 이전 판의 원칙은 없앴다.
- 같은 정보, 같은 계산·저장 예산의 장부는 2026-11-22 기록 §3의 계약을 따른다(§5.3). 학습하는 군의 투입 구간 비용을 「학습이라 따로」로 빼지 않는다.

### 10.3 P1이 다시 쓰는 것

| P0가 먼저 만든 것 | P1이 이어받아 더하는 것 |
|---|---|
| P0-T22(재사용: P1-T01 설계) 용어·시계·장부 필드 | 학습 시계(optimizer step, CMS level, Sleep)와 store 층별 크기 필드 |
| P0-T23(P1-T02) 평가 계약 | 같은 기반 비교의 split, TR-1A(배포 전 학습 비교)의 학습 자료와 평가 자료의 분할. 가정(D-52 추천안) |
| P0-T24(P1-T03) 예산·arm manifest | `hope-`·`mel-` arm의 정의와 같은 상한 |
| P0-T25 기반 선택 spike | 후보별 표가 D-55의 자료가 된다. BS-3은 학습 가능 여부의 선별이므로 P1-T04의 microbenchmark가 실제 기제의 학습 메모리와 속도를 더한다 |
| P0-T26(P1-T06) 정보 원천 생성기 | 같은 생성기를 그대로 쓴다. B Schema의 environment·knowledge 쌍 과제와 F3의 선택 실험을 더한다. P1-T28이 단서가 어려운 칸, context 단위 정답 표지, 고유명 점검 자료, 이웃 context 쌍, 짝지은 world 목록을 더한다(§3.9) |
| P0-T27(P1-T07) 뼈대 E2E | 같은 경로에 두 군의 어댑터 |
| P0-T31(P1-T10) 상태 계약 | 가중치 변화량, 빠른 state, schema store 세 층 |
| P0-T33(P1-T12) 평가 harness | 세 군을 한 보고서에 나란히, 같은 기반 비교와 참고선을 구분해 표시 |
| P0-T36 사전 명세와 봉인, P0-T49 환경 통제 | 학습 run의 manifest와 seed 분리(§13)를 그대로 쓴다 |
| P0-T38 P1 접점 계약 테스트 | 두 군이 같은 묶음을 통과 |

### 10.4 층 R은 회귀 대상이 아니다

제품은 날마다 바뀐다(서버 쪽 모델 갱신, 제품 버전, 한도 정책). 그래서 뒤 phase의 회귀 gate는 층 S만 다시 돈다. 층 R의 결과는 P0 시점의 날짜와 버전이 붙은 참고선으로 남는다. 뒤 phase가 이를 갱신할지는 사용자가 정한다(D-73과 연결). 층 R을 다시 돌리면 새 batch이고 이전 값과 한 표에 섞지 않는다. P1의 보고서에 층 R의 값을 나란히 놓을 때는 참고선 구역에 따로 표시한다(§7.4).

## 11. 이월 설계

**PROPOSAL / NOT RUN.** 아래는 2026-11-18판에서 P0 범위였으나 이번 재편으로 빠진 설계의 요약이다(MD-1202-G). 한 단락씩 줄였고 상세는 이전 판 [18-poc-nonparametric.md (d8f5ccd)](https://github.com/jimmylegendary/full-continual-learning/blob/d8f5ccd26804f7bdebb8077f531d19a3c36cc21b/docs/18-poc-nonparametric.md)의 해당 절에 있다. 어느 phase에서 쓰는지는 2026-12-02 재편안의 ET 사다리 대응(MD-1202-K)이며 가정(D-48 추천안)이다. phase 정의는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md), ET의 정의, 누수 통제, 판정 형식, rubric은 [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md)가 소유한다. 아래 설계에 남은 「NP arm」, 「P0」 같은 말은 이전 판의 뜻이며, 다시 쓸 때는 그 phase의 대조군 정의(§10.2)로 읽는다.

| 이월 설계 | 이전 판의 위치 | 다시 쓰는 곳 (가정, D-48 추천안) |
|---|---|---|
| suite S-B 미시 발견 세계 (ET-0) | 이전 판 §5.2, §5.5(F25, F30), V0-12, P0-R03·R07·R10, P0-T15 | ET-0: P1 ~ P2의 도구 준비와 탐색 |
| suite S-C 재분장한 역사 사례 (ET-1) | 이전 판 §5.3, P0-R11, P0-T19 | ET-1: P3 ~ P4의 탐색 |
| suite S-D frozen LLM 내부 schema 중첩 관찰 (선택) | 이전 판 §5.4, V0-14, P0-R12 | phase 배정 없음(OPEN). B Schema와 TR-2의 관찰 후보 |
| ET-3p run | 이전 판 §6, V0-15, P0-R04·R15, P0-T18 | ET-3p(절차 계약): P4 |
| Sleep-NP | 이전 판 §2.1 ⑪, §3 BF-E3, V0-11, P0-T10 | Sleep 비교의 무학습 대조 후보: P1 이후 |
| 그 밖(NP-1·NP-2, 구조·생명주기·controller 대조, BF 대응표, 문헌, Melete 자산) | 이전 판 §2.5, §3, §3.1, §7.1, §13 | §11.6 |

### 11.1 suite S-B: 미시 발견 세계 (ET-0)

누수 0, 객관 채점, 대량이라는 ET-0의 조건에서 시스템이 원리를 발견하는지 보는 합성 세계다. 생성기는 세계마다 evaluator 전용으로 숨은 구조의 ground truth, 긴장(기존 설명이 안 맞는 관측)의 라벨, 핵심 입력 목록, 새 예측 과제, 정량 진술의 검사 형식을 가진다. 원형은 네 가지다: (a) 숨은 변수·새 개념 도입, (b) 먼 영역에서의 유추 전이, (c) 두 이론의 충돌을 공통 가정의 수정으로 통합, (d) 분류 체계의 빈칸 예측. 발견 수준 L1 ~ L4는 프로그램으로 채점하고 L5는 채점하지 않는다. stream은 docs/17의 구간(형성기, 연구기, 동료 결과)으로 나누며 계획 규모는 world당 항목 약 150, checkpoint 9, checkpoint당 probe 4였다(ESTIMATE). 대조 stream 4종(순서 섞기, 핵심 입력 제거, 무관 world, 다른 결론에 이르는 stream)과 입력 내재 수준 채점으로 특이성을 본다. 새 평가 family 후보 F25(지연 해소 불일치)와 F30(원리 도출과 귀결 예측)을 제안했으나 docs/08에 등록하지 않았다. 다시 쓸 때는 P0(시험대)의 정보 원천 생성기(P0-T26)와 같은 결정론·분할 규칙을 쓰고, 대조군은 §10.2의 규칙으로 정한다. docs/17 §3.1의 ET-0 행은 이 절을 가리킨다.

### 11.2 suite S-C: 재분장한 역사 사례 (ET-1)

실제 발견의 관계 구조, 긴장의 모양, 해소 구조, 단서의 순서, 정량 관계를 보존하고 이름, 상수와 단위, 도메인 어휘, 서사 틀을 바꾼 탐색 suite다. 원형마다 표면 거리가 다른 재분장 3종을 둔다. 기억 없는 모델에게 재분장한 입력이 실제의 어떤 사례인지 묻는 인식 probe와 결론 완성 probe를 던지고, 인식률이 사전 기준 [τ_c]를 넘으면 오염 의심으로 분리 보고한다. 원형을 dev와 sealed로 나누고 sealed는 최종 readout에서 한 번만 연다. 계획 규모는 case당 항목 약 210, checkpoint 14, probe 6이었다(ESTIMATE). 결과는 등급 2 이하, 문구는 「이 재분장 사례에서 같은 모델 안의 arm 사이에 관찰했다」까지다. docs/17 §3.1의 ET-1 행은 이 절을 가리킨다.

### 11.3 suite S-D (선택): frozen LLM 내부 schema 중첩 관찰

[13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md) §10 실험 B의 무학습 관찰판이다. 같은 계열·같은 크기의 Base와 post-training 변형 쌍에서 과제마다 뽑은 vector의 과제 분리도, 주입의 인과 충분성, 교차 주입 간섭, 부분공간 겹침을 재고 무작위 방향과 과제 label 섞기를 대조로 둔다. LLM이 엉킨 schema를 가진다는 가설(USER-HYPOTHESIS)과 post-training이 선택·분리를 만든다는 경쟁 가설을 가중치 갱신 없이 관찰하는 것이며, 분리도나 겹침의 수치는 「분리됨」, 「엉킴」의 증명이 아니다. 등급은 2 이하이고 하지 않으면 「없음」으로 보고한다. 어느 phase에 둘지는 정하지 않았다(OPEN).

### 11.4 ET-3p run

공개 시간캡슐 모델 위에서 ET 절차를 처음부터 끝까지 한 번 도는 실행이다. 목적은 절차, 채점, 누수 감사가 실제로 도는지의 확인이며 발견 여부는 주장하지 않는다. 시스템 쪽 규칙은 여섯이었다: 시스템 안의 모든 생성·판정·검색은 allowlist의 시간캡슐 모델 1종만 쓴다(밖의 호출 0건을 호출 원장으로 확인), 현대 임베딩 모델 금지(검색 key는 `lexical` 또는 그 모델의 `hidden`), 현대 모델은 시스템 밖의 채점 보조와 stream 구성 보조에만, 번역·요약 같은 전처리도 누수 경로로 취급, 항목 날짜 ≤ t의 필터, 시간캡슐 모델 자체의 누수 점검. instruction 판이 없는 base 모델에서는 문서 완성 형식, 후보 로그우도 비교의 정합 판정, 문법 제약 생성으로 돌리는 방법과 한계를 적었다. 계획 규모는 stream 항목 330 / 900 / 2,400, checkpoint 7 / 14 / 28, checkpoint당 probe 6이었다(ESTIMATE, docs/17의 추정). 완주 판정은 docs/17 §10.3의 계약 gate(EC-1 ~ EC-7)에 allowlist 밖 호출 0건과 대조 stream 1개 이상 실행을 더한 것이다. 이번 재편에서 ET-3p의 시스템은 「무학습 NP 시스템」 대신 **P0(시험대)의 `np0` arm**으로 읽는다(MD-1202-K). 대조 arm은 이전 판처럼 어휘 검색의 `lexical-rag`, `base`, `ctx-trunc`다(시간캡슐 모드는 현대 임베딩을 금지하므로 `rag` 대신 `lexical-rag`). 단은 P4(절차 계약)에 둔다. 가정(D-48 추천안).

### 11.5 Sleep-NP

같은 frozen LLM으로 오프라인 정리를 하는 무학습 Sleep이다. 저장된 사례와 schema record를 군집·병합·추상화하고, schema 쌍의 재조합 후보를 생성하고, 저장된 근거에 비춘 자가 검사로 반증된 후보를 버리고, 정리한다. 경험만 한 상태(SE)와 경험 뒤 Sleep을 한 상태(SES)를 비교하고, 같은 호출 예산으로 원문을 다시 읽는 `replay-only`를 대조로 둔다. 오프라인 호출도 예산에 넣는다. 계획값은 1회당 30호출(추상화 10, 재조합 후보 10, 자가 검사 10)이었다(ESTIMATE). 재조합 후보와 추상화는 생성물이며 관측 근거가 아니다. 다시 쓸 때는 HOPE(Sleep)의 Sleep(단기 기억을 장기 parameter로 옮기는 단계)과 비교하는 무학습 대조 후보가 된다. P1의 Sleep 한 번과 P4의 Sleep에 의한 정리에서 쓸지는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md)가 정한다.

### 11.6 그 밖에 이월한 것

- **NP-1과 NP-2.** NP-1은 frozen LLM의 activation에서 뽑은 function / task vector와 hidden-state kNN key–value를 저장·주입하는 잠재 기억이고, NP-2는 고정 특징 위의 닫힌 꼴 선형 expert(파라미터가 있어 「비모수」에 넣을지는 D-16)다. 이번 판에서는 선택 arm `np1`, `np2`로만 남았다. 잠재 artifact의 저장·재시작 재적재·합성 시험(이전 판 V0-13, F31)과 그 대조(`np1-vec`, `np1-knn`, `vec-random`, `vec-swap`)는 이월했다. 근거 문헌(S26, S69, S112, S113, S70, S71, S160)의 확인 수준은 초록 수준이며 이전 판 §3.1에 있다.
- **구조·생명주기·controller·admission·eviction의 대조.** `flat`, `flat-judge`, `always`, `noctl-*`, `random-path`, `create-*`, `evict-*`, `admit-*`, 인과 개입 `swap`, `sel-*`의 정의와 측정은 이전 판 §4.2, §7.1에 있다. 뜻은 `mel-` 절제와 B Schema가 잇는다(§4.4).
- **BF feature와 비모수 대역의 대응.** 이전 판 §3은 BF-A1 ~ BF-H4 32개마다 NP-0 / NP-1 / NP-2의 대역을 적었다. 대역 원칙을 없앴으므로(MD-1202-I) 이 표는 이월하며, feature의 정의는 [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md)가 소유한다.
- **Melete 자산 재사용 후보.** 이전 판 §13은 비공개 Melete 저장소의 고정 커밋에서 가져올 만한 파일 20개 안팎(append-only journal, replay, source 삭제 폐쇄 계산, 결정론 세계 생성기와 식별성 audit, learner view와 oracle 분리, paired world bootstrap, 봉인 프로토콜 등)을 경로와 한 줄 기능만 적었다. P0-T22 ~ T24, T26, T31 ~ T33, T36이 참고한다. 이관 방식은 D-23이다. Melete의 교훈(단순 대조군인 사례 기억이 강했고 학습된 구조의 추가 이득은 입증되지 않았다, ARCHIVE)은 이번 판에서도 유효하다: `rag`와 `ctx-full`이 강할 수 있다고 미리 가정하고 §12.2의 분기를 둔다.


이 절은 2026-12-03 개정에서 내용을 바꾸지 않았다.

## 12. 위협, 한계, 결정 후보

층 R(구독 agent 제품)의 위협이 새로 생겼다. 가장 큰 것은 제품이 같은 기반이 아니라는 점, 서버 쪽 모델이 우리 모르게 바뀐다는 점, 약관상 위치가 회색 지대라는 점이다. 결정 후보는 D-78, D-80, D-81, D-82가 새로 생겼고 D-63 ~ D-67 가운데 층 구성이 바뀌어 추천이 달라진 행이 있다. 번호를 아직 붙이지 않은 설계 선택이 여섯 있다(§12.5).

### 12.1 위협과 한계

| 위협 | 왜 문제인가 | 설계 속의 대응 | 남는 한계 |
|---|---|---|---|
| frozen LLM의 사전 지식 | D 없이도 풀리면 방식의 차이가 아니라 사전 지식을 잰다 | nonce 어휘, `base`의 바닥 확인(L1), 오염 probe(§3.6) | 문서형 renderer에서는 완전히 막지 못한다 |
| 대조군의 약화 | `agent`나 `ctx-compact`가 약하게 구현되면 `np0`가 이겨 보이고 뒤 phase의 Melete도 약한 대조를 이긴 것이 된다 | 같은 dev 조정 횟수(§4.2), 간이판 표기와 설계 차이 기록, 층 R의 실제 제품이 더 강한 `agent` 참고선을 준다, 공개 구현 사용 여부의 결정(D-22, D-66) | 층 S의 간이판과 실제 agent 제품의 차이는 남는다. 제품은 참고선일 뿐이다 |
| 호출 수와 비용의 교란 | 더 많은 호출을 쓴 방식이 더 잘하는 것은 당연할 수 있다 | 같은 예산 상한(층 S), 다섯 값을 나란히 보고, 같은 품질에서의 비용 비교(V0-26 형식 D) | 상한 값의 선택이 결과를 바꿀 수 있다. 상한은 dev에서 봉인한다 |
| 긴 context의 host 시간 | CPU에서 0.85W 입력은 호출 하나에 수 초에서 1분이고 gate가 길어진다 | 층 S의 W를 8,192로 고정(§3.3), 규모만 줄이는 절삭(§8.4) | gate의 `near`와 노트북 readout의 `near`는 같은 token 수다. host와 노트북의 시간은 한 비교에 섞지 않는다 |
| 작은 모델에서의 형식 실패 | 135M급에서 도구 호출, 요약, 판정 형식이 깨지면 arm이 성립하지 않는다 | 형식 준수율을 재고 해당 없음을 이유와 함께 기록(BS-5, BS-6, V0-29) | 같은 기반 비교에서 빠지는 arm이 생긴다(D-55의 입력) |
| 135M급이 근거만으로도 못 푸는 칸 | combine, induced transfer, revise의 전파가 바닥에 붙으면 헤드라인이 줄어든다 | 천장 gate로 칸 단위로 거른다(V0-34). 줄어든 것은 결과가 아니라 상한이다 | 헤드라인이 단순 칸에 한정될 수 있다 |
| 생성기의 인공성 | 반복이 많으면 compaction이 쉽고 방해 조각이 쉬우면 검색이 과하게 유리하다. 템플릿 문체가 단조롭다 | 반복도 보고, 표면이 비슷한 방해 조각, 문서 style(지금은 ledger 한 가지), 난이도는 dev에서만 조정(§3.7) | 합성 원천의 결과를 자연어 일반으로 넓히지 못한다 |
| 「무너짐」의 사후 정의 | 곡선을 본 뒤 무너짐의 기준을 정하면 원하는 결론을 만들 수 있다 | 기준을 봉인 manifest에 쓴다(§7.2) | dev에서 본 곡선이 기준 선택에 영향을 준다. 시도 수를 원장에 남긴다 |
| 생성물 오염 | 요약, 노트, 추상화가 틀리면 이후 답을 오염시킨다 | origin 태그, 근거 root 분리(V0-24) | 생성물의 품질 자체는 보장하지 않는다 |
| 장치·수치 비결정성 | GPU의 부동소수점과 batch 구성으로 같은 입력의 출력이 달라질 수 있다 | 한 비교 안에서 같은 장치, 잡음 바닥 ν(V0-37), 장치를 섞으면 등급 상한 문구 | e2e 시간은 장치마다 다르므로 장치 간 시간 비교는 하지 않는다 |
| 개발자 자유도 | dev 반복과 arm 조정이 사실상 sealed에 대한 조정이 될 수 있다 | 시도 수 원장, candidate 상한(D-05), 독립 검토, sealed 반복 조회 금지 | 사람의 암묵적 선택은 기록되지 않는다 |
| 「실제 갱신」의 읽기 | 등급 2의 「실제 갱신」을 P0에서 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는 것은 새 읽기다 | D-17로 사용자 확인을 올린다 | 거부되면 V0-25 ~ V0-29의 상한은 1이다 |
| 문헌 확인 수준 | TR-1B의 선행 평가와 agent 기억 방법의 근거를 이 문서는 확인하지 않았다 | 선행 사례는 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) §3과 조사 기록 data-spec 2절이 초록·본문 일부 수준에서 정리했다 | 대조군의 대표성을 문헌으로 받치기 전에는 「표준 agent 방식」이라고 쓰지 않는다 |
| **층 R은 같은 기반이 아니다** | 제품의 모델 크기·학습·내장 지시·도구가 P1의 Melete와 다르다. 값이 달라도 원인이 기반인지 방식인지 가를 수 없다 | 참고선으로만 쓰고 문구 규칙(§7.4, V0-41)을 검사기로 막는다 | 층 R과 층 S의 차이를 분리하지 못한다. 통제된 비교가 아니다 |
| **서버 쪽 모델 갱신** | 같은 모델 ID 뒤의 가중치·지시·flag가 우리 모르게 바뀔 수 있다 | 실험 기간을 짧게(가능하면 며칠 안), 날짜와 버전 기록, 시작과 끝의 canary(V0-39) | canary가 잡는 만큼만 안다. 알 수 없는 갱신은 남는다 |
| **제품의 비결정성** | 두 제품 모두 sampling 설정을 노출하지 않는다. 같은 입력에서 답과 token 수가 다르다 | 「greedy」라고 쓰지 않는다. 같은 세션을 반복해 분포를 낸다(V0-37) | 세계 4개와 반복 3회는 작다. 가설 검정을 하지 않는다 |
| **고정 token이 D보다 큼** | Codex CLI는 짧은 prompt에도 입력이 28,216 token이다. 규모 S의 D는 2K ~ 64K라서 비용의 대부분이 D가 아니라 제품 고정 비용일 수 있다 | `base` arm으로 o를 재서 원값과 보정값을 함께 낸다(§5.5, V0-38). 「제품 내장 지시·도구」로 따로 표기 | 보정값은 「D와 과제가 만든 token」의 근사일 뿐이다 |
| **문항을 묻는 방식의 차이** | 층 R은 세션이라 앞 문항이 뒤 문항의 context에 남고 층 S는 독립이다 | 한계로 적는다. 문항 순서를 seed로 섞고 세션 대 단독 대조(V0-40) | 대조는 두 arm, 세계 1개다. 두 층의 값을 한 곡선에 올리지 않는다 |
| **템플릿 문체와 제품의 상호작용** | 제품 agent는 단조로운 템플릿 문서를 실제 문서보다 쉽게 푼다 | 문서 style(지금은 ledger 한 가지), 중립 문장, 렌더링과 규칙 진술의 묶음 효과 문구 | 자연어 일반으로 넓히지 못한다(P5) |
| **약관상의 회색 지대** | 구독으로 무인 실행하는 것을 명시적으로 금지하거나 허용하는 문장을 찾지 못했다. 구독 한도는 「ordinary, individual usage」를 가정한다고 쓰여 있다 | D-78에 올린다. 소량·직렬·한도 보호(§14.4). 보고서에 「구독 로그인으로 수정하지 않은 바이너리를 사용자 본인의 실행기에서 실행했다」를 적는다 | 정책은 바뀐다(날짜와 문서 주소를 보고서에 남긴다). 이용약관 원문은 읽지 못했다 |
| **구독 한도의 공유와 가중** | 사용자의 다른 작업이 같은 한도를 쓴다. token이 한도 %p로 환산되는 식은 비공개다 | 하루 몫 상한, 중단선, 시작 전 사용률 확인(§14.4). 환산은 제품 spike와 batch 앞뒤 사용률로 직접 잰다(§14.3). 사용자의 작업 시간대를 피한다 | 사용자의 다른 세션은 통제할 수 없다 |
| **API 키 혼입** | 환경에 API 키류 변수가 섞이면 구독이 아니라 API 과금으로 간다 | 환경에서 제거하고 인증이 구독 로그인인지 run마다 확인한다(KR-11, V0-32) | |
| **제품의 도구 환경 차이** | Codex CLI는 shell 도구로 임의 명령을 쓰고 Claude Code는 도구를 한정한다. `agent`의 능력이 제품마다 다르다 | 보고서에 적는다. 제품 사이의 우열을 쓰지 않는다 | |
| **제품의 자동 compaction과 모델 재라우팅** | 규모 S에서는 거의 발동하지 않지만 규모 L이나 설정에 따라 발동하고 숨은 호출이 생긴다. 안전 분류기가 모델을 바꿀 수 있다 | 숨은 호출 탐지(V0-38), 모델 불일치 INVALID(V0-39), 자동 전환 옵션을 끈다 | 서버 안의 재시도와 내부 라우팅은 보이지 않는다 |
| **읽지 않고 풀리는 문항** | 점수가 방식의 능력이 아니라 질문의 글이나 꼴에서 나올 수 있다 | 감사가 `known_limits`에 원시 수를 적고 `shortcuts.py`가 다섯 점검(`question-color`, `form-hold`, `form-share`, `piece-hold-cues`, `color-option-balance`)을 문턱으로 판정한다(§3.6) | 1.1판의 transfer·unknown 점수는 근거로 쓰지 않는다. 1.2판도 알려진 길 다섯이 문턱 안임을 확인했을 뿐이며 보지 않은 묶음 재확인과 새 지름길 찾기, 배우는 지름길·문장 규칙 한계가 남는다(§3.8) |
| 누수 감사: 표지의 대조 | 감사가 보지 않는 꼴로 정답 쪽의 것이 learner 파일에 남으면 PASS로 적힌다 | 키, 표지 값, id, 질문 안의 자기 정답이 0건인지 본다(V0-36) | 메타 값의 일부만 표지 값인 것과, 질문에 나온 값이 어느 자리의 것인지는 보지 않는다 |
| 누수 감사: 되묻기의 하위유형 | u1-far나 u4의 표지가 틀리면 하위유형으로 가른 값이 섞인다 | 보류가 정답인지는 재생으로 칸마다 다시 본다 | u1-far의 새 이름이 아는 이름에서 정말 먼지, u4가 묻는 개체가 아는 개체인지는 다시 재지 않는다 |
| 누수 감사: split 사이의 틀 | 세계가 실제로 쓴 틀이 지금 코드의 틀 모음과 다르면 겹침을 놓친다 | split 사이의 L4는 코드의 틀 모음끼리, 세계 안의 L4는 실제 글의 D와 Q를 견준다 | 서로 다른 split의 세계의 글끼리는 견주지 않는다. 굽은 따옴표는 곧은 따옴표로 바꾸지 않는다(지금의 틀에는 없다) |
| 누수 감사: 끝까지 재지 못한 점검 | 재지 못한 것이 통과로 읽힐 수 있다 | 파일을 읽지 못한 것, 계약 위반, 값의 오류는 그 점검의 FAIL로 적는다 | 그 밖의 예외(AttributeError, TypeError)가 나면 결과 파일 없이 명령이 끝난다 |
| 누수 감사: 근거를 정하지 못한 문항 | 그 문항을 보지 않은 점검의 0건이 모두를 본 0건으로 읽힐 수 있다 | 그 문항은 `needs`의 FAIL로 세므로(답 가능하면 L12도) 세계는 통과하지 못한다 | 그 문항의 유효 칸, 칸마다의 정답, 가장 가까운 것은 보지 않는다 |
| 누수 감사: band의 셈 | band가 틀리면 분량으로 가른 값이 섞인다 | 적힌 band를 관측 렌더링의 유효 칸에서 다시 센 것과 견준다 | 목록에 첫째로 적힌 칸을 쓴다. 차례가 뒤섞인 목록이면 가장 앞선 칸이 아닐 수 있다 |
| 누수 감사: 줄의 임자 | 문서의 한 줄이 두 문장의 글일 수 있으면 사라진 근거를 놓칠 수 있다 | `oracle-min`은 줄마다 임자인 문장을 정하고, 근거인지 아닌지를 정하지 못하면 FAIL로 적는다 | 한 줄의 임자 후보가 여럿이어도 모두 근거이면 지나간다. 그래서 근거 둘이 같은 글을 나눠 갖고 셋째 근거의 줄이 사라진 문서는 PASS다(두 문장의 글을 손으로 겹치게 한 세계에서 확인했다). 사전 점검의 dev와 train 세계 열 개에는 그런 줄이 없다(문서의 줄 7,198개가 모두 후보 하나다). 되묻기 문항에서 근거를 정하지 못하면 이 점검은 PASS이고 `needs`가 FAIL로 잡는다 |
| 누수 감사: `known_limits`의 값 | 함께 적는 수를 정확한 값으로 읽을 수 있다 | `known_limits` 자체에는 상태가 없고, 그중 다섯 항목만 `shortcuts.py`가 문턱으로 판정한다(§3.6) | 가족별 점수의 합은 넷째 자리에서 반올림해 적으므로, 다시 합치면 L3의 점수와 0.0001쯤 다를 수 있다. 낱말을 찾는 규칙은 숫자나 밑줄이 붙은 낱말을 다른 낱말로 본다(지금의 세계에는 그런 글이 없다) |
| 채점: 봉인의 확인 앞 | 봉인을 확인하기 전에 정답을 읽으면 봉인의 뜻이 없다 | 정답 파일은 봉인을 확인한 뒤에만 연다 | 확인하기 앞에 정답 폴더의 파일 이름 목록을 한 번 읽는다. 내용은 읽지 않는다 |
| 채점: 고친 합계 기록 | `totals.json`을 손으로 고치고 `DONE`의 hash까지 맞추면 대조를 지날 수 있다 | 장부를 다시 세어 값마다 견준다(V0-20) | 0과 false, 1과 true를 같은 값으로 본다. 값이 다르면 잡는다 |
| 채점: 장부를 한 번 읽지 못한 경우 | 읽기 오류가 다른 사유로 보일 수 있다 | 그런 run은 INVALID로 끝나고 점수가 나가지 않는다 | 첫 읽기만 실패하면 읽지 못했다는 까닭이 사유에 적히지 않는다 |
| 한 번의 읽기 실패 | 저장 장치의 일시적 오류가 판정을 멈추거나 성한 run을 INVALID로 보이게 할 수 있다 | 읽지 못한 것을 통과로 적지 않는다: 채점은 INVALID로 적거나, 맞지 않는 채점 파일을 보고서와 장부의 줄을 붙이는 명령이 거부한다. 감사와 사전 점검은 봉인 파일을 읽지 못하면 결과 파일이나 요약 없이 종료 코드 2로 끝난다(판정을 마친 뒤의 읽기도 그렇다) | 사람이 다시 돌려야 한다. 사전 점검은 새 출력 폴더를 줘야 한다. 장부에 붙은 INVALID 줄은 다시 채점해도 남는다([22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md) §5의 「C4의 한계」) |
| 종료 gate의 통과가 말하는 것 | 통과를 「답을 잘한다」로 읽을 수 있다 | 조건은 경로, 기록, 재현의 대조다(§9.3) | 답의 질에 하한이 없다. 모든 문항에 같은 답을 내는 모델도 지날 수 있다 |
| 종료 gate의 철회 대조 | 철회한 세션과 비교 세션이 같은 잘못을 하면 둘이 같다고 나온다 | 비교 세션의 입력은 gate가 따로 만들고, 남은 조각의 root ID를 차례까지 견준다 | 제품의 철회와 gate의 입력이 같은 잘못을 하면 잡지 못한다 |
| 종료 gate의 남은 프로세스 | 앞 명령의 프로세스가 남으면 재시작을 시험한 것이 아니다 | 명령마다 환경의 표지로 남은 프로세스를 세고, 끝낸 뒤에 다시 센다 | 표지를 지웠거나 `/proc`에서 읽히지 않는 것은 세지 못한다. 명령에 시간 한도가 없어 끝나지 않는 명령은 gate도 멈추게 한다 |
| 종료 gate의 고친 기록 | 판정은 남은 기록만 읽으므로 기록을 고치면 결과가 바뀔 수 있다 | 저장된 판정을 믿지 않고 기록에서 다시 매긴다 | 능력이 모두 거짓인 목록, 빈 글자인 가중치 hash, 빈 파일 hash 목록은 빈 값인데도 조건을 지난다 |
| 생성기: 함수를 직접 부르는 경우 | 명령이 지키는 것을 건너뛰면 기록이 실제와 다른 세계가 생긴다 | `writer.write_world`가 tokenizer 불일치를 거부하고, `WorldParams`가 범위 검증과 경계 튜플 정규화를 수행하며, `audit_splits`·`run_preflight`가 `generator-version`을 판정한다 | 함수 호출자가 서로 다른 split의 세계를 임의 폴더에 섞어 두는 것 자체는 쓰기 시점에 막지 못한다(감사에서 잡는다) |
| 생성기: 훅 | 세계가 만들어진 뒤에 부르는 훅이 문항이나 근거 글을 바꿀 수 있다 | `WorldHook`에는 깊은 사본(`_for_hook`)을 넘기고 `QuestionForm.slots`는 읽기 전용(`MappingProxyType`)으로 보호하며, 감사가 정답과 최소 근거 글을 다시 만들어 견준다 | `oracle-conflict`의 글은 `oracle-min` 감사가 다시 만들어 견주지 않는다 |
| 생성기: 문서의 작은 칸 | 문서 렌더링의 작은 칸에 과제 종류 하나가 통째로 없을 수 있다 | 판정하는 L3가 빈 모집단을 FAIL로 적는다(§3.6) | 생성기는 그런 세계도 쓴다 |

### 12.2 기준선이 기대와 다를 때의 해석과 다음 행동

P0의 결과는 대조군 사이의 비교와 참고선이다. 어느 arm이 이기든 그것은 기준선이며 P0의 실패가 아니다. 결과 상태를 소급해 바꾸지 않는다. 분기의 전체 규칙은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §7이 소유한다.

| 상황 | 해석 | 다음 행동 | 금지 |
|---|---|---|---|
| `np0`가 `agent`, `rag`, `ctx-compact`와 같거나 못하다 (V0-28) | 이 원천과 이 모델에서 schema 형태의 외부 기억은 단순한 방식보다 낫지 않았다. Melete의 교훈과 같은 방향이다(ARCHIVE) | 그대로 보고한다. 뒤 phase의 Melete는 가장 강한 대조군(이긴 arm)과 비교한다. 병목(검색 key, 추상화 품질, 판정 임계)을 분리해 보고한다 | `np0`만 다시 조정해 이기게 만들기 |
| `ctx-full`이 `near`까지 가장 강하다 | 한도 안에서는 그대로 다 쓰기로 충분하다는 기준선이다 | 그대로 보고한다. 비교의 무게는 `over2`와 비용 곡선으로 옮긴다 | 한도 안의 결과를 숨기기 |
| 모든 arm이 `over2`에서 바닥에 붙는다 | 원천이 너무 어렵거나 과제가 식별되지 않는다 | dev에서만 난이도를 조정한다. 봉인 뒤라면 INCONCLUSIVE로 남기고 새 manifest와 새 cohort | 봉인 뒤 기준 변경 |
| `base`가 바닥이 아니다 | 사전 지식이나 누수로 풀린다 | 원천과 renderer를 고치고 오염 probe를 강화한다. 통과 전에는 봉인하지 않는다 | 그대로 봉인 |
| 층 S의 후보에서 `agent`나 `np0`가 성립하지 않는다 | 그 크기에서 그 방식은 해당 없음이다 | 이유와 함께 기록하고 D-55의 입력으로 올린다 | 성립하는 것처럼 문구 유지 |
| 135M급이 근거만으로 푸는 칸이 거의 없다(천장 gate 미통과) | 기반이 너무 약하거나 형식 병목이다 | 형식 병목이면 평가 방식을 바꾸고(모든 arm에 같게) 아니면 360M 등으로 기반을 올리는 안을 사용자에게 올린다(§6.7의 대안 순서) | 근거 없는 칸을 헤드라인에 남기기, 문항을 모델 출력으로 고르기 |
| 층 R의 제품이 층 S보다 훨씬 잘하거나 못한다 | 제품은 모델 크기·학습·내장 지시가 다르다. 예상된 결과다 | 날짜와 버전이 붙은 참고선으로 보고한다. 방식 효과와 기반 효과를 가르지 않는다 | 「Melete가 제품보다 낫다(못하다)」를 통제된 비교처럼 쓰기 |
| 제품 spike에서 한도 소비율이 하루 몫에 비해 너무 크다(readout이 며칠 이상 걸린다) | 구독으로 돌릴 수 있는 규모를 넘는다 | §9.4 절삭 3과 5를 먼저 적용하고 D-81을 다시 묻는다. 모든 제품의 한도 보호값은 사용자가 정한 대로 둔다 | 상한 완화, 다른 계정·모델·API 키·제품으로 넘어가기 |
| 격리 확인(V0-32)이 FAIL이다(사용자 설정이나 메모리가 섞임) | 그 run의 값은 참고선으로도 못 쓴다 | 그 run을 INVALID로 두고 원인을 고친 뒤 새 batch로 다시 돈다 | 값을 보고 INVALID를 풀기 |
| 한도에 닿았다 | 한도 보호가 동작한 것이다 | 즉시 멈추고 한도가 풀린 뒤 같은 run ID로 재개한다 | 다른 계정·모델·API 키·제품으로 바꿔치기 |
| Contract와 Product는 PASS인데 readout이 INCONCLUSIVE | 표본, 식별성, 검정력 가운데 무엇이 부족한지 구분한다 | 사용자에게 보고하고 결정을 받는다 | 자동 진행, 같은 cohort 재사용 |
| BLOCKED(권한, 인프라, 비용 승인 없음) | 실험 질문을 보존한 실행을 못 한 것이다 | 멈추고 구체적으로 보고한다 | 다른 모델·장비·권한으로 바꿔치기 |

### 12.3 D-56: 「정해진 분량의 정보」의 선택

D-56은 2026-12-02 재편에서 새로 만든 결정이다(MD-1202-G). 결정 표의 행은 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유하고, 여기서는 이 문서의 선택지와 추천을 적는다(PROPOSAL).

| 선택지 | 내용 | 장점 | 약점 |
|---|---|---|---|
| (a) 합성 세계 | 이전 판 suite S-A 생성기를 분량 축에 맞게 키운다(§3.7). 짧은 관측 조각 | 사전 지식과 무관, 객관 채점, 결정론, P1이 같은 생성기를 쓴다 | 자연어와 멀고 compaction과 agent가 할 일이 적다 |
| (b) 지어낸 세계의 문서 | (a)의 같은 잠재 구조를 문서 형식으로 렌더링한다 | 문서다운 조각이라 compaction과 agent가 실제로 일한다. 정답과 근거는 생성기가 안다 | 템플릿 문체가 단조롭다. 문장 생성에 현대 모델을 쓰면 누수 경로다 |
| (c) 외부 공개 자료 | 모델의 지식 마감 뒤의 글 묶음, 공개된 지어낸 세계의 문서 등 | 실제 분포의 자연어 | 분량, 라이선스, 누수, 과제 생성 가능성을 후보마다 확인해야 한다. 후보 14개가 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) §4에 있다 |
| (d) 섞기 | (a)와 (b)를 주 판정, (c)를 복제·보조로 | 통제와 현실성을 함께 | 일이 가장 많다 |

**추천:** (d)의 한 형태다. (a)와 (b)를 같은 생성기의 두 renderer로 두고 P0의 주 판정 원천으로 쓴다. 템플릿 renderer만 쓰고 현대 모델로 문장을 다듬지 않는다. (c)는 P5의 자연어 확대나 복제 원천으로 다시 본다. 이 문서는 이 추천을 **가정(D-56 추천안)** 으로 두고 §3을 썼다. 행렬(§8)의 조각 길이는 렌더링별 값(관측 약 38 token, 문서 약 185 token)이다.

### 12.4 가정의 표: 가정이 바뀌면 이 문서에서 달라지는 곳

| 가정 | 내용 | 이 문서에서 기대는 곳 | 바뀌면 |
|---|---|---|---|
| D-48 (a) | TR-1이 각 phase의 주 판정이고 ET는 그 뒤에 판정 대상이 된다 | §1.3(P0에 ET 없음), §7.3(V0-12·V0-15의 이동), §11(이월한 ET 설계의 phase 배정) | (b)면 ET-0이 P0의 판정 대상으로 돌아온다. §11.1의 suite S-B와 V0-12를 P0로 되돌리고 행렬과 작업 표에 이전 판 P0-R03·R07·R10, P0-T15 상당을 더한다 |
| D-51 (i) | schema는 context별 low-rank 변화량이다 | §10.1의 장부(store의 층별 크기, 내리기·올리기) | 직접 영향은 없다. 장부 필드의 단위(변화량의 rank와 bytes)가 바뀐다 |
| D-52 (a) | TR-1A는 공통 checkpoint 위의 추가 학습 비교부터 한다 | §1.3(TR-1A는 P1부터), §10.3(분할) | (b)면 처음부터 학습하는 비교의 자료 분할이 P0-T23의 평가 계약에 더해진다 |
| D-53 (a) | e2e 시간은 정보 투입 구간과 과제 구간을 따로 잰다 | §5.1, §5.6, §10.1, V0-20, V0-26, 행렬의 `time_h_feed`와 `time_h_task` 열 | (b)면 투입 구간의 시간은 보조 장부로 내리고 V0-26의 e2e는 과제 구간만 본다. 투입 구간의 호출과 token은 그래도 센다 |
| D-55 (a) | P1의 기반은 135M급에서 시작한다. 같은 기반 agent 비교는 P5 | §6.2(135M이 기본 후보), §6.3, §8.2(층 S의 135M 중심, 360M의 sealed는 조건부), §10.2 | (b)나 (c)면 1.7B급의 행(dev, sealed)이 조건부에서 필수로 바뀌고 층 S의 행렬이 늘며 host gate가 길어진다. 노트북에서 1.7B급의 학습은 제한이 크다 |
| D-56 (d) | 같은 생성기의 합성 세계와 지어낸 세계 문서를 주 판정 원천으로 | §3 전체, §8의 조각 길이와 칸별 문항 수, V0-34, P0-T26 | (c)(외부 자료)를 주 원천으로 하면 §3의 세계 모형과 점검표를 새로 쓰고 T26이 바뀐다 |
| D-57 (되묻기 뒤 create) | 찾지 못했을 때 되묻기 뒤 사용자의 답이나 추가 경험이 오면 새 schema를 만든다 | §10.1의 과제 계약(되묻기는 응답 범주이며 TR-1B 기본 절차에 사용자 답 단계를 넣지 않는다), D-65 | 다른 순서가 정해지면 P1의 과제 계약에 「되묻기 뒤 답을 주는 단계」를 넣을지 다시 정한다 |

### 12.5 새 결정 후보 (D-63 ~ D-67, D-78, D-80 ~ D-82)

결정의 정의와 상태는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유한다. 이 표는 이 문서의 선택지와 추천, 비용, 사용자가 해야 하는 일이다(PROPOSAL). D-79(P1의 증명 수준)는 P1 상세 계획이 소유한다. 어떤 비용도 승인되지 않았다.

**D-63 ~ D-67.** 이번 설계로 추천이 달라진 곳은 마지막 열에 적었다.

| ID | 결정 | 선택지 | 추천 | 비용 발생 | 사용자가 해야 하는 일과 이번 설계로 달라진 점 |
|---|---|---|---|---|---|
| D-63 | 도구 loop가 되는 크기의 확인용 1.7B급 모델(2026-12-02판의 「층 (ii)의 1.7B급」) | (a) SmolLM2-1.7B-Instruct(135M과 같은 계열) (b) Qwen3-1.7B(Qwen3-0.6B와 같은 계열) (c) 둘 다 | (a). 기반 선택 spike의 확인용 하나면 충분하다. P1의 기반 계열을 따른다(D-55, D-01과 함께) | 가중치 다운로드(작음) | 하나를 고르거나 추천을 받아들인다. **달라진 점:** 층 S의 본 행렬에서 빠지고 확인용으로 내려갔다. Qwen3-0.6B가 병행 후보에 있다 |
| D-64 | host 종료 gate의 served context 한도 | (a) 8,192로 줄여 gate를 돌린다 (b) 모델 카드 한도로 gate를 돈다 | (a). 층 S의 모든 후보에 8,192를 쓴다 | 없음 | **달라진 점:** 8B를 host에서 돌리지 않으므로 이 결정은 층 O를 다시 열 때만 의미가 있다. 층 S는 W를 8,192로 고정했다(§3.3). 결정은 필요 없다 |
| D-65 | 보류·되묻기 응답의 채점 | (a) 추정 답만 채점 (b) 보류·되묻기를 별도 범주로 세고 정답률과 따로 보고하며 추정 답이 있으면 그것도 채점 (c) 되묻기 뒤 사용자 답을 주고 다시 채점 | (b). §3.5의 범주(`hold_clean`, `hold_askback`, `hold_estimate`, `confab`, `hold_spurious`)가 (b)의 구체화다. (c)는 D-57과 함께 P1 이후에 본다 | 없음 | 추천을 받아들인다. **달라진 점:** 없다. 구체화됐다 |
| D-66 | `agent` arm의 충실도 | (a) 고정 도구 묶음의 자체 간이 loop와 설계 차이 기록 (b) 공개 agent 구현 하나를 그대로 사용 (c) 둘 다 | (a)부터. 층 S의 `agent`는 (a). 층 R의 제품 agent가 (b)의 역할 일부를 참고선으로 한다 | (b)는 구현·계산 비용. 층 R은 구독 한도 | 층 R을 받아들이면(D-78) 따로 고르지 않아도 된다. **달라진 점:** 실제 제품이 참고선으로 들어와 (b)의 필요가 줄었다 |
| D-67 | 분량 단계의 기준 | (a) 모델마다의 served 한도 W에 대한 비율 (b) 모든 층에 같은 절대 token 수 | (a)를 주 축으로 하고 그림에는 절대 token 축을 함께 낸다 | 없음 | 추천을 받아들인다. **달라진 점:** 층 S는 W가 모든 후보에서 8,192라서 두 축이 같다. 층 R에는 적용되지 않는다(모든 칸이 제품 한도 안). 규모 L은 인위로 줄인 제품 창 W_R을 기준으로 한다 |

**D-78, D-80, D-81, D-82 (새로 생김).**

| ID | 결정 | 선택지 | 추천 | 비용 발생 | 사용자가 해야 하는 일 |
|---|---|---|---|---|---|
| D-78 | P0의 참고 층을 구독 agent 제품(Claude Code, Codex CLI)으로 두고 8B 임대 층을 선택으로 내릴지. 구독으로 무인 실행하는 것의 약관상 위치를 받아들일지 | (a) 구독 로그인으로 소량·직렬·한도 보호 규칙 아래 무인 실행한다(기본안) (b) API 키로 실행한다(선례가 이쪽이다) (c) 층 R을 두지 않는다(층 S만, 층 O는 선택) (d) 구독 agent 제품을 주 대조군으로 쓴다(층 S는 보조). 사용자의 물음은 이렇게도 읽을 수 있다 | (a). 사용자의 제안(물음의 형태)을 따르고 추가 금전 비용이 없다. (d)는 제품의 모델이 P1의 Melete와 기반이 달라 통제된 비교가 되지 않고 결과가 제품의 버전에 묶여서 기본안으로 삼지 않았다. 약관상 위치는 명시적 금지도 허용도 찾지 못했다(§6.5). 소량·직렬·한도 보호로 위험을 줄이고 정책 변경에 따라 멈춘다 | (a) 구독의 주간 한도(제품당 하루 10%p 이하 제안, §14). API 키가 환경에 섞이면 API 과금이 되므로 막는다(KR-11). (b) 금전 비용이 든다(미추정). (c) 없음 | 약관상 위치를 받아들일지 정한다. 제품별 모델·effort를 확인한다(P0-T42 뒤 후보를 제시한다). 제품 로그인 상태를 확인한다. Codex CLI의 인증 연결은 사람이 한다(D-82) |
| D-80 | Antigravity(`agy`)의 사용 범위 | (a) 자동 실행에서 제외하고 사람이 직접 도는 소수 run만(기본안) (b) 쓰지 않는다 (c) 자동 실행에 포함한다 | (a). 약관은 headless 모드를 허용하지만 도구를 끄는 옵션이 없어 통제가 약하고(결과 등급 상한이 필요하다), 한도 초과분이 AI credit 과금으로 넘어갈 수 있다. 이 저장소 작업의 운영 판단은 계정 위험 때문에 무인 자동 호출을 하지 않는 것이다 | 구독 한도와 사람의 시간(소수 run: 세계 1개 × arm 3개). (c)는 약관 위반은 아니지만 도구를 끌 수 없고 초과분이 과금으로 넘어갈 수 있어 운영 판단으로 보류한다 | (a)면 사람이 직접 돈다(P0-T48). 시작 전에 초과 과금 설정(AI credit)이 「자동으로 쓰지 않음」인지 사람이 확인한다 |
| D-81 | 제품 한도 근처의 큰 분량 시험(규모 L)을 넣을지, 구독 한도의 하루 상한 | 규모 L: (a) 넣지 않는다(규모 S만, 기본안) (b) 얇게 넣는다(세계 4개, 한도의 0.85배와 2배, 승인 뒤) (c) 넓게 넣는다. 하루 상한: (i) 제안값 유지 (ii) 더 느슨하게 (iii) 더 엄격하게 | 규모 L은 (a)로 시작하고 제품 spike와 규모 S readout의 소비율을 본 뒤 (b)를 다시 묻는다. 상한은 (i): 시작 전 주간 사용률 60% 이상이면 시작하지 않고, 제품별 하루 10%p 이하, 주간 80% 또는 5시간 창 70%에서 중단한다. 이 숫자는 근거가 아니라 사용자의 다른 작업을 보호하려는 제안값이다 | 구독 한도. 규모 L(b)의 양은 §8.2와 §14.2에 논리 입력 token으로 적었다(Claude Code 약 55.7M, Codex CLI 약 76.9M, ESTIMATE). 한도 소비율은 제품 spike 뒤에 환산한다 | 상한의 숫자를 정한다. 평소 작업하는 시간대(피할 시간)를 알려 준다. 규모 L을 승인할지 정한다 |
| D-82 | 로컬 장비 준비: host 설치, 노트북 점유와 전원 설정, Codex CLI의 실험용 설정 폴더 | (a) host와 노트북을 쓰고 Codex CLI는 분리된 설정 폴더를 쓴다(기본안) (b) host만 쓴다(노트북 readout을 host로 돌린다. 시간이 몇 배다) (c) 설정 폴더를 분리하지 않는다(사용자의 호출 기록과 지시 파일이 섞일 수 있어 권하지 않는다) | (a) | 금전 비용 없음. 디스크(가중치 수백 MB ~ 수 GB), 노트북의 장시간 점유, 전력 | (1) host에 Python 환경과 PyTorch CPU 빌드를 설치하도록 허가한다. (2) 후보 모델의 가중치와 임베딩 모델의 다운로드를 허가한다. (3) 노트북을 AC에 연결하고 절전과 최대 절전을 끄고 덮개를 닫아도 계속 실행되게 설정한다(사용자만 바꿀 수 있다). 점유할 수 있는 시간을 정한다. (4) Codex CLI 실험용 설정 폴더에 인증 연결을 한다(사람이 한다. 인증 파일을 AI가 읽거나 복사하지 않는다) |

**결정 번호를 따로 붙이지 않은 설계 기본값.** 이번 개정이 정한 설계 가운데 사용자가 바꿀 수 있는 것이다. 사전 명세의 봉인(P0-T36) 전까지 바꿀 수 있다. 「가」는 D-03(구조 family), 「다」는 D-65(보류·되묻기의 채점)와 함께 본다.

| 선택 | 내용 | 선택지 | 추천 | 비용 발생 | 사용자가 해야 하는 일 |
|---|---|---|---|---|---|
| 가 | family 2를 보고선 상속(F2)으로 확정하고 순서 추론을 낯선 구조 전용 F3으로 내릴지(D-03 (b)의 변경) | (a) F2 상속 + F3 | (a). 순서 추론은 combine의 근거 수와 revise의 전파를 정의하기 어렵고 상속은 깊이, 전파, 예외가 한 규칙에서 나온다 | 없음 | D-03의 정리 |
| 나 | 천장 gate의 기준과 정책(§3.5) | (a) Wilson 하한 ≥ 0.60, 칸 단위로 거름 (b) 점추정 ≥ 0.75 (c) gate 없이 전부 보고 | (a). 점추정 기준은 문항 수가 작으면 흔들린다. gate 없이는 135M급의 결과가 바닥 효과로 오해되기 쉽다 | 없음 | 추천을 받아들이거나 값을 정한다(봉인 전) |
| 다 | 헤드라인 readout을 선택지 없는 생성으로 두고 선택 모드를 보조로 둘지(D-65와 함께) | (a) 생성이 헤드라인 (b) 선택 모드가 헤드라인 | (a) | 없음 | 추천을 받아들인다 |
| 라 | 규칙 진술 묶음(관측 + induced, 문서 + stated)을 기본으로 받아들일지 | (a) 묶음 + dev 전용 가르기 (b) 네 칸을 sealed에서 모두(비용 2배) | (a). 결과 문구에 「묶음 효과」를 명시한다 | (b)는 층 S의 sealed 시간이 2배 | 추천을 받아들인다 |
| 마 | 낯선 구조를 F3으로 충분하다고 볼지, 설계자가 본 적 없는 F4를 hash로 예약할지 | (a) F3 (b) F3 + F4 예약 | (b). 미지의 구조에서의 형성 주장이 필요할 때 대비한다. 비용은 거의 없다 | 없음 | 추천을 받아들이거나 (a)로 단순하게 간다 |
| 바 | 층 R readout의 세계 4개를 sealed 세계의 앞 4개로 쓸지, 층 R 전용 세계로 따로 둘지 | (a) sealed 앞 4개(같은 D에서 층 S와 층 R의 값이 나란히 있다. 봉인 뒤라 프로토콜을 gate-R로 먼저 점검한다) (b) 전용 세계 4개를 같은 manifest에서 함께 봉인 | (a) | 없음 | 추천을 받아들인다 |

### 12.6 이 문서가 기대는 기존 결정

결정의 정의와 상태는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 소유한다. 이 표는 이 문서에서 어디에 쓰이는지만 적는다.

| 결정 | 이 문서에서 |
|---|---|
| D-01, D-20, D-55 | 층 S의 후보 모델(§6.2). D-55는 같은 기반 `agent` 비교를 P1에서 할지 P5에서 할지도 묻는다. 기반 선택 spike(P0-T25)가 자료를 낸다 |
| D-03 | P1의 구조 family. 이 문서는 F1과 F2를 쓰고 순서 추론을 F3로 내린다(§3.8, 선택 가) |
| D-04 | 임대 GPU의 비용 승인. 기본 계획은 쓰지 않는다. 층 O를 열 때만 |
| D-05 | 통계 계획과 candidate 상한(§3.10, §7.2, P0-T36) |
| D-16 | `np2`를 「비모수」 주장에 넣을지. 이번 판에서도 `np2`는 선택 arm이다 |
| D-17 | 등급 2의 「실제 갱신」을 P0에서 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는 새 읽기(§7, 사용자 확인 대기) |
| D-18 | sealed readout을 P0 종료 gate에 넣을지(§9.3) |
| D-19 | 층 O의 모델과 backend, 가중치 확보(§6.1). 기본 계획에서는 쓰지 않는다 |
| D-21 | hold 경로. CORE-5로 방향이 정해졌다는 읽기가 있다([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) §8). P0의 `np0`는 보류 경로를 가진다 |
| D-22 | 간이판 대조의 충실도와 `np0`의 판정 분리(§4.2, §4.3) |
| D-23 | 구현 위치와 Melete 파일 이관(§11.6) |
| D-46 | 층 O의 서빙 방식. 기본 계획에서는 쓰지 않는다 |
| D-56 | 정보 원천(§12.3) |
| D-57 | 되묻기 뒤 create의 순서(§10.1, §12.4) |
| D-73 | 회귀에서 UJ0의 범위. 이번 설계에서 회귀는 층 S만 돈다(§10.4) |
| D-74 | 평가 harness의 질문 배치 실행. 층 S의 노트북 시간을 줄일 수 있다(§8.3) |

## 13. 환경 통제

환경 통제는 층마다 다르다. 층 R은 닫힌 제품이라 격리와 고정으로 섞임을 막고, 통제할 수 없는 것은 날짜와 버전을 붙여 보고하고 일부 run을 반복해 잡음을 잰다. 층 S는 환경 lock과 결정성 설정으로 같은 장치에서 bitwise 재현을 목표로 한다. 장치 사이는 판정 일치율로만 약속한다.

**PROPOSAL.** 점검표의 근거는 조사 기록 [agent-backends.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/agent-backends.md) A4(제품)와 [base-env-compute.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/base-env-compute.md) E5, E6, E10(로컬)이다. 제품 쪽 옵션은 공식 문서와 `--help` 출력으로 확인한 것이고 제품 spike(P0-T42)에서 이 호스트의 버전으로 동작을 확인하기 전까지 가정이다. 점검표의 항목 번호 KR-nn(층 R)과 KS-nn(층 S)은 이 문서 안에서만 쓰는 번호다.

### 13.1 층 R 점검표 (KR)

| ID | 항목 | Claude Code | Codex CLI | 확인 방법 |
|---|---|---|---|---|
| KR-01 | 사용자 설정·memory·hook·MCP·skill 차단 | 안전 모드(`--safe-mode`)와 지정한 MCP만 허용, slash command 끔. 관리형 설정이 있으면 남으므로 확인한다. 안전 모드와 별개의 `--bare`는 구독 로그인을 못 읽어 쓸 수 없다 | 사용자 설정과 규칙 파일 무시, 설정 폴더 분리, memory 기능이 꺼져 있는지 확인, skill 지시 끔, hook 끔 | 시작 이벤트의 도구·MCP·plugin 목록이 비어 있거나 지정한 것뿐. Codex는 호출별 기록의 첫 요청 정보 |
| KR-02 | 지시 파일(CLAUDE.md, AGENTS.md) 차단 | 작업 폴더 상위에 파일이 없고 안전 모드가 끈다 | git 루트가 없는 빈 폴더, 프로젝트 지시의 최대 byte를 0으로(효과는 spike). 전역 지시는 설정 폴더 분리로 차단 | 첫 요청의 입력 token이 빈 호출 기준 o와 같은가 |
| KR-03 | 작업 디렉터리 격리 | run마다 새 폴더(저장소와 사용자 홈 밖). 이전 run의 파일 없음. D는 읽기 전용 사본 | 같음. 권한 프로필(beta)로 읽기 범위를 작업 폴더로 한정 | 폴더 밖 읽기를 일부러 지시한 시험(PS-02, PS-09)에서 거부 |
| KR-04 | 모델 ID·effort 고정과 응답 모델 일치 | 전체 이름, effort 지정. fallback 모델을 주지 않고 안전 분류기에 따른 자동 전환을 끈다. 응답 메시지의 모델을 기록 | 전체 이름, effort 명시(설정을 무시하므로 반드시 명시), 서비스 등급 명시. 호출별 기록의 모델과 재라우팅 이벤트 기록 | 요청 모델 = 응답 모델(V0-39) |
| KR-05 | 버전 기록 | 제품 버전 기록, 자동 업데이트 끔, 실험 중 업데이트 금지 | 같음. 설치 경로 hash | 시작과 끝에 두 번 기록. 다르면 그 구간 INVALID |
| KR-06 | 날짜·시각 | run마다 시작·종료 UTC | 같음 | 장부 |
| KR-07 | 한 번에 하나씩 | 직렬. 같은 제품의 두 프로세스를 동시에 돌리지 않는다 | 직렬. 공식 문서도 같은 인증 사본을 한 작업 흐름만 쓰라고 한다 | 장부의 시작·종료 시각이 겹치지 않는가 |
| KR-08 | 순서 무작위화 | arm × 칸 × 세계 × 반복의 순서를 seed로 섞고 arm을 교차(interleave)해 시간대 효과를 줄인다 | 같음 | 순서 파일 hash. 모든 arm이 같은 세계·같은 문항 부분집합을 쓴다 |
| KR-09 | 재시도 규칙 | 형식 오류 1회, 서버 오류 1회, 시간 초과 1회(중단 신호로 끊는다). 거부는 재시도하지 않는다. 재시도는 별도 호출로 기록 | 같음. 모델 재라우팅이 보이면 재시도 없이 그 run을 INVALID로 | 원장 |
| KR-10 | 한도 도달 | 즉시 멈춘다. 다른 계정·모델·API 키·제품으로 넘어가지 않는다. 한도가 풀린 뒤 같은 run ID로 재개 | 같음 | 중단과 재개 시각을 장부에 |
| KR-11 | API 키 혼입 방지와 인증 방식 | 환경에서 API 키·인증 토큰·엔드포인트·클라우드 연결 변수를 모두 제거(`env -u`). 인증 방식이 구독 로그인인지 확인 | API 키 계열 변수 제거. 인증 방식은 로그인 상태 확인 명령으로 본다(인증 파일의 내용을 읽지 않는다) | 장부에 「구독 인증」 표시 |
| KR-12 | 원시 출력의 보존과 hash | stdout(json), stderr, 종료 코드, prompt 파일, schema, 환경 변수의 이름 목록(값 제외)을 run 폴더에 저장하고 sha256을 장부에 | 같음 + 호출별 기록 파일의 사본과 sha256 | 장부 |
| KR-13 | 비밀·개인정보 | D와 Q는 합성이라 개인정보가 없다. 장부와 산출물에 대화 본문 대신 hash | 같음 | 사전 검사 |
| KR-14 | 추가 통신·부작용 차단 | telemetry와 자동 업데이트 등 비필수 통신을 끄는 설정(효과는 spike). 서버 flag에 따른 동작 변동을 줄이는 설정은 「제품 그대로」에서 멀어지므로 선택 사항이며 사용자가 정한다 | 웹 검색 끔, 하위 agent·goals·apps 도구 끔, 분석 전송 끔 | 시작 이벤트와 호출별 기록 |
| KR-15 | 숨은 호출과 재라우팅 탐지 | 합계 − 가시 호출 합계(V0-38). 재라우팅 이벤트 | 같음 | V0-38, V0-39 |
| KR-16 | canary | readout의 시작 전과 끝난 뒤에 같은 문항 묶음 | 같음 | V0-39 |

**통제할 수 없는 것 (닫힌 제품).**

| 항목 | 영향 | 보고 방법 |
|---|---|---|
| 서버 쪽 모델 갱신(같은 ID의 가중치·시스템 지시·flag 변경) | 시간에 따라 결과가 변한다 | 실험 기간을 짧게, 날짜와 버전 기록, 시작과 끝에 canary |
| 서버 부하와 지연 | e2e 시간이 흔들린다 | 반복, 시각 기록, P50과 P95 병기. 층 S와 층 R의 시간을 같은 곡선에 올리지 않는다 |
| 샘플링 비결정성 | 같은 입력에서 답과 token 수가 다르다. 두 제품 모두 sampling 설정을 고정하는 옵션이 없다 | 같은 run을 반복해 분포를 보고하고 「greedy」라고 쓰지 않는다 |
| 내부 지시·도구 정의 | 고정 token이 크고 버전마다 바뀐다 | 빈 호출 기준 o를 run마다 측정(§5.5) |
| 숨은 호출·재시도·모델 재라우팅 | token, 시간, 모델이 변한다 | 탐지 규칙(§5.7), 모델 불일치 run은 INVALID |
| 사용자의 다른 작업이 같은 한도를 쓴다 | 한도에 닿는 시점을 예측할 수 없고 서버 부하가 는다 | 하루 상한(§14.4), batch 앞의 사용률 기록 |
| 약관·정책 변경 | 이용 가능 여부 | 날짜와 문서 주소를 보고서에 |

### 13.2 층 S 점검표 (KS)

| ID | 항목 | 규칙 | 확인 |
|---|---|---|---|
| KS-01 | 환경 lock | uv로 lock 하나를 만들고 host(편집과 가중치 없는 단위 시험), CPU 인스턴스, GPU 인스턴스가 같은 lock을 쓴다. Python 3.12.x, PyTorch 2.9.1(host와 CPU 인스턴스는 CPU 빌드, GPU 인스턴스(runcrate)는 CUDA 12.8 빌드), transformers 4.57.6, safetensors 0.6.2를 후보로 둔다(과거 노트북에서 남긴 선행 기록이 같은 조합이다. host의 시스템 Python은 3.14라서 맞추는 편이 낫다). 빌드 변종별 hash를 lock에 남기고 lock 파일의 sha256을 manifest에 쓴다 | 같은 lock으로 CPU 인스턴스와 GPU 인스턴스에 설치해 같은 판정이 나오는가 |
| KS-02 | 코드 | git commit hash와 working tree가 깨끗한지(dirty 여부와 diff hash)를 기록한다. 깨끗하지 않으면 실행을 거부하거나 INVALID로 둔다 | manifest |
| KS-03 | 모델 | revision(commit hash), 가중치 파일 hash, tokenizer 파일 hash, chat template 문자열 hash, special token 표. revision을 명시하고 로컬 파일만 읽는다 | manifest, 불일치 시 거부 |
| KS-04 | 가중치 불변 | 세션 전후 가중치 hash가 같다 | V0-18 |
| KS-05 | 환경 변수 | 해시 seed 고정, CUDA의 workspace 설정, 스레드 수 변수, tokenizer 병렬 끔을 명시한다 | manifest에 기록 |
| KS-06 | 결정성 | 난수 seed 고정, 결정적 알고리즘 사용 설정, cudnn benchmark 끔, 스레드 수와 고정 코어(CPU 0 ~ 7). PyTorch 공식 문서가 릴리스, commit, platform, CPU와 GPU 사이의 재현을 보장하지 않는다고 명시한다 | 같은 manifest 2회가 같은가(§13.5) |
| KS-07 | decode | greedy(temperature 0, top_k 1, 반복 억제 없음). 최대 출력 token과 종료 조건을 arm별로 고정한다. Qwen3 계열은 thinking을 끈다. 평가 prompt는 harness 틀이다 | manifest |
| KS-08 | seed 다섯 | world_seed, init_seed, order_seed, sample_seed, harness_seed를 따로 기록한다(§6.4) | manifest |
| KS-09 | dtype과 양자화 | 한 비교 안에서 하나만 쓴다. 양자화 종류가 결과를 바꾼다 | manifest |
| KS-10 | 공유 host의 시간 통제 | 실행 전후의 CPU·메모리 압박(PSI), 가용 메모리, load average를 기록하고 임계(제안: 10초 평균 압박 0.1 초과 또는 가용 메모리 8GB 미만)를 넘으면 그 구간에 「오염」을 표시한다. CPU 0 ~ 7에 고정, 시작 직후 warmup 1회는 버린다. 같은 실행을 최소 3회 반복해 중앙값과 최소·최대를 낸다. 정해진 간격으로 고정 microbenchmark(예: 135M으로 2K token prefill 5회)를 돌려 host 속도의 흔들림을 기록하고 정규화한 시간을 원시 시간과 함께 낸다 | 시간 비교는 같은 장치에서 통제한 값만 한다 |
| KS-11 | 장치 사이의 허용오차(자리표시) | L0 같은 장치·같은 환경의 재실행: 출력 token id 완전 일치. L1 같은 장치에서 스레드나 batch만 다름: 판정 일치율 [99.9%], 로그우도 차이 [1e-4] 이하. L2 CPU와 GPU의 fp32: 판정 일치율 [99.5%], 로그우도 차이 [1e-3] 이하. L3 bf16과 fp32: 판정 일치율만 약속하고 값은 ν를 잰 뒤에 정한다. 종료 gate의 재시작 동등(UJ0 ⑥)은 L0에서, 장치 사이는 L2를 기준으로 한다 | §13.5의 측정으로 채운다 |
| KS-12 | 산출물 위치 | 저장소 추적 파일(manifest, ledger, 결과표, 작은 json)은 한 phase 50MB 이하. 큰 산출물(checkpoint, 원시 출력)은 별도 대용량 디스크에 두고 저장소에는 hash와 경로 규칙만 둔다. host의 시스템 디스크는 여유가 작다(2026-12-03 측정: 약 70GB 남음, 93% 사용) | 디스크 점검 |
| KS-13 | GPU 인스턴스(runcrate) 원격 실행의 운영 | 연결이 끊겨도 run이 이어지게 장기 프로세스를 서비스나 tmux 세션에서 띄운다. 시작 전에 GPU 클럭·온도, 사용 가능 VRAM, 디스크를 점검하고 실행 중 60초 간격으로 GPU 클럭·전력·온도·메모리를 로그에 남긴다. run 단위(세계, arm, 모델)로 쪼개고 끝났을 때 완료 표식을 쓰며 이미 끝난 단위는 건너뛴다. 첫 spike에 연결 단절 시험(끊고 5분 뒤 다시 붙어 진행을 확인)을 넣는다 | P0-T49의 완료 판정 |

### 13.3 manifest 필드

run manifest는 실행 시작 전에 쓰고 봉인한다(sha256을 ledger에 기록). 저장 상태(schema bundle)의 manifest([07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md) §5)와 한 파일로 합치지 않는다. 겹치는 필드(기반 모델 revision 등)는 같은 이름과 같은 값을 쓴다.

| 묶음 | 필드 |
|---|---|
| 식별 | run ID, 상위 run ID(재개·재실행), 시작·종료 시각(UTC), 의도(가설 id, 판정 기준 봉인 id) |
| 코드와 환경 (층 S) | 코드 commit과 dirty hash, lock 파일 hash, 장치(CPU 모델, GPU 모델·driver·CUDA·compute capability, 스레드 수와 고정 코어), PyTorch·transformers 버전, flag와 환경 변수의 이름 |
| 모델 (층 S) | 모델 id, revision, 파일 hash, dtype, 양자화, tokenizer와 chat template hash |
| 제품 (층 R) | 제품과 버전, 요청한 모델·effort, 응답한 모델, 인증 방식, 시작 이벤트의 도구 목록, 옵션 목록, 설정 폴더 hash, 작업 디렉터리의 파일 목록 hash, 지시문과 schema hash, 빈 호출 기준 o, 구독 한도 사용률의 전후, canary id |
| 데이터 | 생성기 판, 세계 hash, 분할 id, 문항 부분집합 id, 봉인 manifest hash |
| 실행 | seed 다섯, decode 설정, harness 설정(batch 구성, 질문 배치, 조각 묶음 크기, 최대 context W), arm과 군 id, 예산(호출 수, 입력 token, 출력 token, 저장 bytes, 도구 호출 수, wall의 여섯 항목. 비교에 허용오차가 없다), 입력·출력 파일 hash 목록, 순서 파일 hash |
| 결과와 환경 상태 | 종료 상태(OK, INVALID, FAILED와 이유), 호스트 상태(load average, 압박 값, 가용 메모리, GPU 클럭·온도 요약) |

### 13.4 run 기록 구조

```text
experiments/<phase>/runs/<run_id>/
  manifest.json      실행 시작 전에 쓰고 봉인한다(sha256을 ledger에 기록)
  events.jsonl       append-only 이벤트(시작, 세션 요약, 재개, 오염 표시, 종료)
  metrics.jsonl      호출별 token과 시간
  totals.json        실행기가 run을 닫을 때 쓰는 장부 합계(낸 행을 파일과 따로 센 값)이고 채점기가 metrics.jsonl과 다시 대조한다
  model_records.jsonl  군이 건넨 레코드. 남길 줄이 없으면 파일도 없다
  raw/               제품의 원시 출력(stdout, stderr, 종료 코드, 호출별 기록 사본). 큰 것은 별도 디스크
  outputs/           층 S의 기록 셋
    calls.jsonl        연산마다의 원시 출력(생성이면 출력 token id, 문자열, 상위 5개 log-prob)과 모델에 넣은 글의 hash 둘: template을 적용한 글의 input_sha256, 적용하기 전의 글의 prompt_sha256. 학습과 Sleep 호출의 줄은 input_sha256이 null이다
    predictions.jsonl  (문항, 칸)마다 처음 받은 답
    reasks.jsonl       다시 물은 답. 채점에 쓰지 않는다
    derived.jsonl      군이 만든 글과 질문에 사용한 context 목록. 남길 줄이 없으면 파일도 없다
  carried.jsonl      앞 칸의 예측을 옮긴 기록(옮긴 문항이 있을 때만)
  result.json        채점기의 출력(원시 출력과 함께 장부와 정답 파일을 읽어 만든다)
  score_meta.json    result.json에 자리가 없는 사실(근거 자격과 그것을 막은 조건, 리허설 표시, 채점한 때의 manifest와 DONE의 sha256, 돌지 않은 칸, 질문과 답의 근거 대조)
  DONE               종료 상태와 출력 hash 목록. 뒤에 생기는 carried.jsonl, result.json, score_meta.json은 목록에 없다
experiments/<phase>/runs/eval-<hash>.report/   fcl eval의 보고서(report.json과 report.md). 세션 하나의 fcl report는 <run_id>.report/에 쓴다
experiments/<phase>/runs/ledger.tsv   run마다 한 줄. 앞 줄의 sha256을 넣어 변조를 감지한다
experiments/<phase>/results/*.tsv     ledger와 result.json에서 스크립트가 만든 표. 손으로 고치지 않는다
experiments/<phase>/seals/<id>.json   판정 기준의 봉인(가설, 임계값, 선택 규칙)
```

규칙은 다섯이다. 결과표의 모든 숫자는 run ID를 가리킨다. ledger는 줄 추가만 한다. INVALID와 FAILED도 지우지 않고 ledger에 남긴다. 사람이 만든 요약 문서는 results의 hash를 인용한다. 채점은 원시 출력과 함께 장부와 정답 파일을 읽는 독립 단계라서 같은 기록에서 다시 채점할 수 있다. 한 run은 읽기 방식 하나로 돌고 그 방식이 run manifest에 봉인된다(`--mode`). 장부 끝 줄의 변경과 잘림은 밖에 적어 둔 끝 hash로 잡는다(`fcl-eval ledger verify --expected-head`).

`question_match`는 봉인된 읽기 방식에서 기록의 질문과 답의 근거를 대조한다. Transformer 군에서는 세계의 문항으로 첫 입력을 다시 만들어 원시 기록의 hash와 견주고, 답과 불가 응답의 근거도 확인한다. 입력을 재구성할 수 없는 군에서는 `asked`의 요청 hash, 답과 재질문의 원시 출력 또는 되묻기 틀, 첫 질문의 불가를 뒷받침하는 token 계수를 대조한다. 만든 글을 적는 방식에서는 생성 당시 원시 출력과 그때까지 들어온 조각을 확인하고, 문항별 목록의 순서로 입력을 다시 만든다. 생성 지시와 정답이 입력에 섞였는지는 별도의 감사 범위다. 어긋난 대조는 그 run의 근거 자격을 막는다.

**기록의 판.** `score_meta.json`은 `fcl.score-meta/v2`, `report.json`은 `fcl.eval-report/v2`, 종료 gate의 `gate_result.json`은 `fcl.gate-result/v1`이다. 보고서와 장부 추가는 앞 판의 채점 파일을 거부한다. 원시 기록이 남은 run은 `fcl-eval score`로 다시 채점할 수 있다. `fcl eval`은 기존 장부 줄의 manifest와 metrics hash가 맞으면 앞 판이나 형식 오류가 있는 채점 파일을 다시 채점하고, 새 `result.json`의 hash도 장부와 견준다. 장부 줄은 그대로 보존하며, 이미 확인된 다른 DONE이나 carried의 기록은 거부한다.

### 13.5 반복 잡음의 측정

**층 S (V0-37, noise-S).** 같은 manifest(같은 seed, 같은 장치, 같은 스레드)로 2회 실행해 출력 token id와 상위 log-prob를 비교한다. 같으면 결정적이다(ν = 0). 다르면 차이를 기록한다. 다음으로 한 요인씩(스레드 8에서 16, 고정 코어 해제, batch 구성 변경) 바꿔 반복하고 판정 일치율과 로그우도 차이의 최댓값·분위를 요인별로 낸다. 장치를 바꾸는 비교(클라우드의 CPU 인스턴스와 GPU 인스턴스)는 같은 입력에서 정확도 차이와 로그우도 차이를 따로 재서 KS-11의 표를 채운다. ν는 허용오차의 하한이다. 허용오차는 ν보다 작게 약속하지 않는다.

**층 R (V0-37, V0-39, V0-40, noise-R).** 세 가지다. (1) **반복.** 세계 2개(`agent`는 1개)에서 같은 세션을 두 번 더 돌려 readout의 값과 합쳐 3회로 만든다. 같은 문항의 답 일치율, 정답률의 반복 간 범위, 출력·thinking token과 시간의 변동계수를 낸다. (2) **canary.** readout의 시작 전과 끝난 뒤에 세계 1개, 칸 in, `base`와 `ctx-full`을 한 번씩 돈다. 두 값의 차이가 사전 허용을 넘으면 그 구간을 INVALID로 둔다. (3) **세션 대 단독.** `ctx-full`과 `rag`에서 세계 1개의 같은 문항 12개를 세션 대신 문항마다 새 프로세스로 묻고 세션의 값과 비교한다. 모든 run의 시각을 기록하고 arm을 교차해 시간대 효과를 줄인다.

## 14. 한도 예산과 일정

층 R은 구독의 주간 한도를 쓴다. 규모 S의 층 R 전체는 논리 입력 token으로 Claude Code 약 0.62억, Codex CLI 약 1.35억이고(ESTIMATE) 한도 소비율(%p)은 계정의 플랜에 달린 값이라 이 문서에 적지 않고 제품 spike에서 재서 사용자에게 따로 보고한다. 필요한 날 수는 그 값과 하루 몫 규칙(LG-2)으로 정해진다. 한도 보호는 규칙 여섯(LG-1 ~ LG-6)이다. 일정은 필수 작업 기준 약 13주다.

### 14.1 run 하나의 token 식과 한도 환산

한 세션의 논리 입력 token 식과 변수는 §8.3의 층 R 표에 있다. 세션 하나의 예(칸 near, 문서 렌더링)도 같은 곳에 있다. 한도 소비의 환산은 다음 식이다.

- 한도 소비(%p) = 논리 입력 token(백만 단위) × κ. κ는 계정의 플랜과 제품의 집계 방식에 달린 값이라 이 문서에 값을 적지 않는다. 제품 spike(PS-13)에서 재고, 제품별 한도 예산과 필요한 날 수는 그 값으로 계산해 사용자에게 따로 보고한다.
- 하루에 돌릴 수 있는 세션 수 = ⌊하루 몫(%p) ÷ 세션당 %p⌋. 하루 몫은 LG-2의 10%p(제안)다.
- 논리 입력의 99% 안팎이 cache 읽기일 것으로 본다(agent 세션에서는 앞 호출의 입력이 다음 호출에 다시 실리기 때문이다. 어림). 구독이 cache 읽기를 어떻게 가중하는지는 비공개이므로 논리 token과 비캐시 token을 둘 다 적고 한도 소비는 따로 잰다(§14.3).

### 14.2 규모별 어림

층 R readout(세계 4개, 칸 in·near·over2, 렌더링 둘, 제품 둘, arm 다섯 + `base-agent`)의 제품·arm별 값이다.

| 제품 | arm | 세션 수 | 호출 수 | 논리 입력 token | 출력 token | 시간(h) |
|---|---|---|---|---|---|---|
| claude | `base` | 4 | 48 | 0.17M | 7.2K | 0.11 |
| claude | `base-agent` | 4 | 96 | 1.59M | 14.4K | 0.32 |
| claude | `ctx-full` | 24 | 288 | 3.45M | 43.2K | 0.66 |
| claude | `ctx-compact` | 24 | 392 | 1.48M | 85.8K | 0.89 |
| claude | `rag` | 24 | 288 | 2.69M | 43.2K | 0.66 |
| claude | `agent` | 24 | 2,304 | 44.74M | 0.35M | 7.7 |
| claude | 합계 | 104 | 3,416 | 54.12M | 0.54M | 10 |
| codex | `base` | 4 | 48 | 1.49M | 7.2K | 0.24 |
| codex | `base-agent` | 4 | 96 | 2.85M | 14.4K | 0.57 |
| codex | `ctx-full` | 24 | 288 | 11.36M | 43.2K | 1.4 |
| codex | `ctx-compact` | 24 | 392 | 12.24M | 85.8K | 1.9 |
| codex | `rag` | 24 | 288 | 10.59M | 43.2K | 1.4 |
| codex | `agent` | 24 | 2,304 | 75.16M | 0.35M | 13 |
| codex | 합계 | 104 | 3,416 | 113.69M | 0.54M | 19 |

제품 spike, gate, readout, 반복 잡음을 합친 제품별 총량이다.

| 제품 | 세션(또는 프로세스) 수 | 호출 수 | 논리 입력 token | 출력 token | 시간(h) |
|---|---|---|---|---|---|
| claude | 142 | 4,045 | 61.85M | 0.64M | 12 |
| codex | 141 | 4,044 | 134.53M | 0.64M | 22 |

`agent`가 논리 입력 token의 대부분이다. Codex CLI에서 약 66%, Claude Code에서 약 83%다. 한도가 모자라면 §9.4의 절삭 3과 5를 먼저 적용한다. 고정 token의 가정에 대한 민감도는 아래 표다. 제품 spike(PS-08)에서 Codex CLI의 고정 token을 줄일 수 있으면 Codex CLI의 소비가 절반 아래로 내려간다.

| 시나리오 | 제품 | 논리 입력 token |
|---|---|---|
| 기본 가정(Codex o = 28,200, Claude 도구 켠 o = 15,000) | claude | 54.12M |
| 기본 가정(Codex o = 28,200, Claude 도구 켠 o = 15,000) | codex | 113.69M |
| Codex o를 10,000으로 줄임(PS-08 결과가 좋을 때) | claude | 54.12M |
| Codex o를 10,000으로 줄임(PS-08 결과가 좋을 때) | codex | 51.52M |
| Codex o = 10,000, Claude 도구 켠 o = 6,000 | claude | 32.52M |
| Codex o = 10,000, Claude 도구 켠 o = 6,000 | codex | 51.52M |

규모 L(선택, 승인 뒤)은 세계 4개, 칸 0.85배와 2배(인위로 줄인 제품 창 200,000 token 기준 가정), 문서 렌더링, `ctx-full`은 0.85배만(2배는 불가), `ctx-compact`는 묶음 20,000 token과 요약 상한 2,000 token이다.

| 제품 | 세션 수 | 호출 수 | 논리 입력 token | 시간(h) |
|---|---|---|---|---|
| claude | 32 | 1,172 | 55.70M | 3.5 |
| codex | 32 | 1,172 | 76.93M | 6.3 |

### 14.3 한도 소비를 재는 방법

token에서 한도 %p로 가는 변환표는 제품 spike(P0-T42)에서 만든다. 구독 한도가 token을 어떻게 가중하는지는 공개돼 있지 않다.

- **Codex CLI.** 호출 전후의 주간 사용률을 호출별 기록의 사용률 필드에서 읽는다. 사용률이 정수 %라서 세션 하나(1% 미만으로 예상)로는 분해능이 모자란다. 같은 설정의 세션 10 ~ 20개를 묶어 변화량을 재고 나눈다(PS-13). 측정 중에는 사용자의 다른 Codex 작업을 쉬어 달라고 부탁한다.
- **Claude Code.** 한도 이벤트의 사용률과 상태를 run마다 기록하고, batch의 앞뒤에 사용률 조회를 보내 구조화된 응답의 주간·5시간 행의 차이를 낸다. 분해능이 정수인지 소수인지는 PS-12에서 확인한다. 5시간 창이 있으므로 한 batch가 한 창을 넘기지 않게 크기를 정한다.
- **기록.** 매 batch의 앞뒤 사용률(%p), 한도 이벤트, 중단과 재개 시각을 장부에 남긴다. 규모 S readout이 끝나면 실측 κ로 규모 L의 어림을 고친다.
- **공개하지 않는 것.** 사용률의 실제 값, 환산 계수 κ, 플랜의 등급과 창 구조, 계정 식별 정보는 비공개 장부에만 두고 공개 저장소와 공개 보고서에 넣지 않는다. 공개 보고서에는 token, 호출, 시간과 한도 보호 규칙을 지켰는지만 적는다.

### 14.4 하루 상한 규칙 (LG-1 ~ LG-6)

아래 숫자는 근거가 아니라 사용자의 다른 작업을 보호하려는 **제안값**이다. D-81에서 사용자가 정한다. `fcl limit`(§2.4)와 P0-T43이 이 규칙을 집행한다(V0-33).

| ID | 규칙 | 내용 |
|---|---|---|
| LG-1 | 시작 전 점검 | batch를 시작하기 전에 두 제품의 주간·5시간 사용률을 읽어 장부에 적는다. 주간 사용률이 60% 이상이면 그날 실험을 시작하지 않는다 |
| LG-2 | 하루 몫 | 그날 실험이 쓰는 한도는 제품별로 주간 한도의 10%p 이하다. 넘기기 직전에 batch를 멈추고 남은 run은 다음 날로 미룬다 |
| LG-3 | 중단선 | 실험 중 주간 사용률이 80%에 닿거나 5시간 창 사용률이 70%에 닿으면 즉시 멈추고 사용자에게 보고한다 |
| LG-4 | 우회 금지 | 한도에 닿아도 다른 계정·모델·API 키·다른 제품으로 넘어가지 않는다. 기다렸다가 같은 run ID로 재개한다 |
| LG-5 | 시간대 | 사용자가 평소 작업하는 시간대를 피해 배치한다. 시간대는 사용자가 정한다 |
| LG-6 | 단위 | 한 batch는 같은 제품·같은 arm 묶음이다. 무작위 순서는 batch 안에서 섞는다. 한 batch는 5시간 창 하나를 넘기지 않는다 |

### 14.5 층 S의 계산 자원

층 S는 구독 한도를 쓰지 않는다. 클라우드의 CPU 인스턴스(runcrate의 CPU 상품이나 OCI)와 GPU 인스턴스(runcrate)의 시간이 자원이다. 노트북은 쓰지 않는다. host에서는 실제 가중치를 돌리지 않는다. 합계는 §8.2의 규모 「작게」다(ESTIMATE). 아래 시간 어림은 옛 host와 노트북을 전제로 낸 지난 값이며(노트북 처리량은 근거 없는 어림이었다) 인스턴스에서 잰 값이 아니다. 새 시간 어림은 내지 않았다.

| 항목 | 장치 | 시간 어림 | 점유 방식 |
|---|---|---|---|
| 기반 선택 spike(핵심 후보 3종: 135M, 360M, 1.7B 확인용) | CPU 인스턴스, GPU 인스턴스 | 약 2.4시간(병행 후보 2종을 더하면 약 1.5시간 더) | 직렬 |
| 층 S gate | CPU 인스턴스 | 핵심 arm 중간 약 3.8시간(낙관 2.5 ~ 비관 7.6). `agent`를 열면 약 7.5시간 | 직렬, 하룻밤 |
| dev pilot 1회(135M과 360M) | GPU 인스턴스 | 약 22시간. 3 ~ 5회면 약 65 ~ 109시간 | 며칠 연속 점유. run 단위로 재개 |
| sealed readout(135M) | GPU 인스턴스 | 약 38시간(360M을 열면 약 39시간 더, `agent`를 열면 135M에서 약 54시간, 360M에서 약 57시간 더) | 며칠 연속 점유 |
| 층 S의 반복 잡음 | CPU 인스턴스, GPU 인스턴스 | 약 0.2시간 | 직렬 |

### 14.6 일정안

작업 시간(§9.1)을 세 줄기(층 S 기반, 층 S arm, 층 R)에 나누고 주 30 작업 시간을 가정한 달력이다(ESTIMATE). 승인 대기는 넣지 않았다. 주 번호는 반올림했다.

| 주 | 층 S 기반 줄기 | 층 S arm 줄기 | 층 R 줄기 | 사용자가 하는 일 |
|---|---|---|---|---|
| 1 | P0-T22, T24, T23 | | | D-78, D-80, D-81, D-82를 정한다. D-55와 D-56의 가정을 확인한다 |
| 2 ~ 3 | P0-T49, T26 | | P0-T42(제품 spike), T40 | 설치와 가중치 다운로드를 허가한다(D-82). 제품 로그인과 Codex 인증 연결을 한다. P0-T42 뒤 모델·effort를 확정한다 |
| 3 ~ 4 | P0-T25(기반 선택 spike), T27 | | P0-T41, T43, T44 | 기반 선택 spike의 결과를 받아 D-55의 자료로 쓴다. 한도 보호값을 확인한다 |
| 5 | P0-T50 | P0-T28, T29(시작) | P0-T45(층 R gate 묶음) | |
| 6 ~ 7 | P0-T33(시작) | P0-T29, T30, T31, T32 | | |
| 8 ~ 9 | P0-T33, T38, T34 | | | |
| 9 ~ 10 | P0-T36(dev pilot과 봉인) | | | 봉인 manifest를 승인한다. sealed readout을 gate에 넣을지(D-18) 정한다 |
| 10 ~ 11 | P0-T37(sealed readout) | | P0-T46(층 R readout, 한도 보호가 허용하는 날) | 사용자의 작업 시간대는 층 R 호출을 피한다 |
| 12 ~ 13 | P0-T39(종료 gate), P0-T51 | | | 종료를 승인한다 |

**기간 어림.** 필수 작업 시간 약 464시간. 위 일정(세 줄기, 주 30시간)은 약 13주다. 이 표의 주 번호는 그 가정에서 나온 것이고, agent 세션이 하루 10 ~ 16 작업 시간씩 돌면 가장 긴 줄기가 약 2.5 ~ 4주로 줄고 여기에 run 대기와 승인 대기가 더해진다(§9.2). 세 줄기 주 40시간이면 약 10주, 세 줄기 주 20시간이면 약 18주, 두 줄기 주 30시간이면 약 14주, 한 줄기 주 30시간이면 약 15.5주다. 선택 작업(P0-T35, T47, T48, 약 40시간)은 기간에 넣지 않았다. 계산은 단순한 목록 일정이며 실제 대기(승인, 한도, 노트북 점유)에 따라 늘 수 있다.

## 변경 기록

| 날짜 | 판 | 바꾼 것 | 근거 |
|---|---|---|---|
| 2026-11-18 | 첫 판 | P0(NP) 비모수 POC 설계(V0-1 ~ V0-17, P0-T01 ~ T21, P0-R01 ~ R16) | USER 2026-11-18 요청, MD-1118 |
| 2026-12-02 | 주석 | 머리에 2026-12-02 보충(추론 시점 비교와의 대응)을 더함. 본문은 그대로 | USER 2026-12-02 핵심 재진술 |
| 2026-12-02 | 개정 | P0(시험대)로 다시 씀. 범위를 TR-1B 시험대와 Transformer 방식 대조군으로 좁히고 빠진 설계를 §11로 이월. V0-18 ~ V0-30, P0-T22 ~ T39, P0-R17 ~ R901과 [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv)를 새로 씀. 고정 주소 [4d7e702](https://github.com/jimmylegendary/full-continual-learning/blob/4d7e702/docs/18-poc-nonparametric.md) | USER D-49·D-54, MD-1202-A ~ Q |
| 2026-12-03 | 개정 | 「P0(시험대) 상세 계획」으로 개정. 대조군의 층을 층 S(같은 기반 소형 모델), 층 R(구독 agent 제품, 참고), 층 O(8B 임대 GPU, 선택)로 나눴다. §3을 조사 기록의 생성 명세로 다시 썼다. 층별 arm 표와 문항을 묻는 방식(§4), 다섯 값의 층별 추출과 고정 token 보정(§5), 모델·제품 표와 기반 선택 spike(§6), 검증 V0-31 ~ V0-41(§7), 새 행렬 [p0-exec-matrix-v2.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/p0-exec-matrix-v2.tsv)(P0-R902 ~ R1461, §8), 작업 P0-T40 ~ T51(§9), 위협과 결정 후보 D-78, D-80 ~ D-82(§12), 환경 통제(§13), 한도 예산과 일정(§14)을 더했다. §11은 바꾸지 않았다. P0-T22 ~ T39의 번호를 유지하고 바뀐 것을 표시했다 | USER 2026-12-03, MD-1203-1 ~ 10 |
| 2026-12-03 | 검토 반영 | P1 상세 계획의 독립 기술 검토에 따라 정답 표지를 두 단위(schema 단위, context 단위)로 나누고(§3.9), P1이 더하는 재료(단서가 어려운 칸, learner 쪽 고유명 추출기, 점검 자료)와 P1의 「같은 노출을 받은」 Transformer 적응 arm을 P1 접점(§10)에 적었다. P0의 범위, arm, 행렬, 작업 시간은 바뀌지 않았다 | [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §1.2의 CP-19 ~ CP-26, §5.4, §5.5 |
| 2026-12-03 | 검토 둘 반영 | 원문 충실도 검토와 문서 간 정합 검토의 지적을 반영했다. 구독 한도의 소비율(%p)과 환산 계수의 값, 플랜을 짐작하게 하는 서술을 뺐다(계정에 달린 값이라 공개 문서에 적지 않는다. 표는 token과 시간까지만 적는다, §14). 사용자의 물음을 달리 읽는 경우(제품을 주 대조군으로)를 §1.1과 D-78의 선택지 (d)에 적었다. D-80의 비용 칸, 종료 gate의 층 R 부분이 D-78에 따라 달라지는 것, 일정 환산의 근거(가장 긴 줄기 약 260시간)를 고쳤다 | [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md) §10 |
| 2026-12-30 | 코드에 맞춤 | 시험대의 지금 코드와 다른 서술을 고쳤다. 명령의 인자와 종료 코드(§2.4), 보조 지표의 자리와 매칭의 한계(§3.5), L3의 통과가 뜻하는 것과 알려진 한계와 감사의 나머지 점검(§3.6, §7.1), 수정의 비율과 생성기의 알려진 한계(§3.7, §3.8), 기반 선택 spike의 첫 실측이 있는 곳(§6.7), 지금 있는 종료 gate 스크립트(§9.3), 시험대의 한계(§12.1), 기록의 판(§13.4). P0의 arm, 행렬, 문턱, 작업 시간은 바뀌지 않았다. 실제 가중치로 도는 종료 gate는 NOT RUN이다 | 이 저장소의 `fcl/`, `experiments/p0/`, `tests/p0/`를 읽은 것 |
| 2026-12-30 | 종료 gate의 결과 | 시험대 MVP의 종료 gate를 실제 135M으로 돌려 PASS한 것과 CPU 처리량(BS-4)을 잰 것을 상태 주석, §6.7, §8.4, §9.3에 적었다. 설계, 문턱, 옛 어림의 표는 바뀌지 않았다 | [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-30-exit-gate/README.md) |
| 2026-12-31 | 1.2판 세계 생성기와 감사 반영 | `fcl-world-1.2` 개정(전제 색 제거, 되묻기 꼴 차용과 스무 줄 몫 표, 끊긴 보고선·들른 기록·조각 배치, 색 어휘 `russet`→`maroon`·`saffron`→`cobalt` 교체, `p_neutral = 0.30`), 감사 다섯 지름길 문턱(`shortcuts.py`)·`generator-version`·사전 점검 기본 dev 20세계, 질문 표지(`u1` `accommodate`), 1.2판의 닫힌 항목과 남은 한계(배우는 지름길, 문장 단위 규칙·재학습 결정 나무, 근거 사용 조건)를 §3.3, §3.4, §3.6, §3.8, §3.9, §12.1에 반영했다. 이번 확인에서 실제 가중치·CUDA·GPU 실행과 보지 않은 묶음 검증은 NOT RUN이다 | [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/README.md), [tables.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/tables.md) |

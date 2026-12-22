# 22. P0(시험대) ↔ P1(모델) 계약

> 상태: **PROPOSAL** (2026-12-23). 구현 전의 설계 계약이다. 실행한 것은 없다(NOT RUN).
> 근거: USER 2026-12-08의 역할 분배(「melete benchmark : benchmark set 구성 및 update, test」, 「melete : melete main 개발」)와 USER 2026-12-23의 착수 승인. 두 계획([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md), [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md))의 작성 쪽이 각각 낸 초안을 합치고 서로의 검토를 반영했다.
> 핵심과 어긋나면 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md)가 앞선다.

## 한눈에 보기

- 두 역할이 있다. **시험대 역할(P0)**은 benchmark set과 시험을 맡는다: 시험 정보와 과제, 채점, 기준선(Transformer 군의 학습 없는 대조 방식), 실행기(CLI와 runtime), 측정 장부, 판정용 실행. **모델 역할(P1)**은 Melete 본 개발을 맡는다: HOPE(Sleep) 군과 Melete 군, 세 기제, 학습.
- 두 역할은 서로의 코드를 고치지 않는다. 서로에게 필요한 것은 이 문서의 여섯 항목(C1~C6)에 적고, 계약 테스트로 확인한다.
- 판정용 실행(phase의 종료 gate, 봉인 판독)은 시험대 역할이 돌린다. 모델 역할이 만든 군도 시험대 역할이 돌려 판정한다(PROPOSAL, 사용자 확인 전).
- 구현 코드는 이 저장소의 `fcl/` 패키지에 둔다(D-23 (a), USER 2026-12-23 승인).

## 1. 원칙

1. 상대의 폴더를 고치지 않는다. 필요한 변경은 이 계약을 먼저 고친 뒤에 한다.
2. 계약에 적힌 것은 계약 테스트(`tests/contract/`)로 확인한다. 테스트는 시험대 역할이 쓰고 양쪽이 돌린다.
3. 모델 역할의 확장은 모델 역할의 폴더(`fcl/model/`)에 두고 시험대 역할의 패키지를 import해서 만든다. 시험대 역할의 폴더 안에 모델 역할 소유의 폴더를 두지 않는다.
4. runtime은 군 어댑터를 `fcl/contracts/`의 등록표(군 이름 → import 경로)로 찾는다. `fcl/runtime/`은 `fcl/model/`을 직접 import하지 않는다. CLI도 모델 역할의 하위 명령을 같은 등록 방식으로 받는다. 모델 역할만 쓰는 의존은 선택 의존 묶음으로 둔다.

## 2. 코드 배치와 소유

| 경로 | 내용 | 쓰는 역할 |
|---|---|---|
| `fcl/contracts/` | 군 어댑터 인터페이스와 등록표, session 프로토콜 봉투, 장부·파일 형식 schema, 되묻기 응답 틀의 상수 | 시험대 역할이 초안을 쓴다. 확정 뒤의 변경은 이 문서를 먼저 고친다 |
| `fcl/cli/`, `fcl/runtime/` | CLI, runtime 프로세스, backend, state store, 계량기, 환경 통제, 원격 인스턴스의 준비·실행·회수 도구 | 시험대 역할 |
| `fcl/bench/` | 세계 생성기, 채점기, 누수·천장 점검, Transformer 군의 학습 없는 방식, 보고서 | 시험대 역할 |
| `fcl/model/` | HOPE(Sleep)·Melete 군 어댑터, 세 기제, Sleep, 학습기, 학습하는 Transformer arm, 시험 재료의 확장(`data_ext/`), 모델 역할 전용 채점(`eval_ext/`) | 모델 역할 |
| `tests/contract/` | 계약 테스트 | 시험대 역할이 쓰고 양쪽이 돌린다 |
| `tests/p0/`, `experiments/p0/`, `research/p0/` | 시험대 역할의 시험, 실행 설정, 기록 | 시험대 역할 |
| `tests/p1/`, `experiments/p1/`, `research/p1/` | 모델 역할의 시험, 확인 실험, 기록 | 모델 역할 |
| `pyproject.toml`, `uv.lock`, `fcl/__init__.py`, `tests/conftest.py` | 공용 환경 | 시험대 역할이 초안을 쓴다. 그 뒤의 변경은 이 문서의 변경 기록에 남긴다 |

가중치, checkpoint, 원시 출력 같은 큰 산출물은 저장소에 넣지 않는다. 저장소에는 작은 manifest, 요약 표, hash만 둔다.

## 3. 항목별 계약

### C1 시험 정보와 과제의 파일 형식

- 정해진 곳: [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md)의 부록 A와 §6.5, docs/18 §3.3·§3.6·§3.8~§3.9.
- `oracle/pieces.jsonl`에 `schema_case`(기존 case), `context_case`, `proper_nouns`, `cue_hard`(기본값 false)를 둔다. 앞의 셋은 생성기가 세계를 만들 때 한 번에 계산한다. 이름 단서를 지운 렌더링과 그 식별 audit은 모델 역할의 확장이 `cue_hard=true`로 만든다.
- 분량 칸의 경계를 파일로 둔다: `learner/cuts.json`(칸마다 조각 수와 유효한 문항 id. 정답 정보 없음). 칸의 경계는 조각 수로 고정한다. 기반별 token 수는 tokenizer 식별자를 붙인 별도 파일에 두고 세계의 hash에 넣지 않는다.
- 세계의 manifest는 `world_manifest.json`, 봉인 파일은 `seal_manifest.json`, run의 manifest는 `manifest.json`으로 이름을 나눈다. 생성 모드와 선택 모드의 문항 파일을 나눈다.
- 학습용 세계의 재료(이름 집합, 문장 틀, seed 범위, 분할 사이의 중복 검사에 쓰는 hash 목록)는 생성기가 내준다. 세 분할이 겹치지 않는다는 검사는 한 곳(시험대 역할의 누수 점검기)에 있어야 한다. 모델 역할은 그것을 읽어 학습 에피소드의 구성만 만든다. 학습기는 학습용 분할의 정답만 읽고, runtime은 어떤 정답 경로도 받지 않는다.
- OPEN: 학습 에피소드, 형성 대본, 이웃 쌍, 짝지은 world의 파일 이름과 형식. 모델 역할이 제안하고 시험대 역할이 생성기의 확장 지점으로 받는다.
- 시점: schema는 시험대 MVP의 계약 task 뒤, 실제 생성은 생성기 task 뒤. 모델 역할은 확인 실험의 dev 반복과 P1-T06·T28 전에 필요하다.

### C2 대조 방식을 실행하는 인터페이스

- 정해진 곳: docs/18 §2.4·§4, docs/21 §8.1.
- runtime과의 통신은 stdio JSON-lines다. 요청은 `{"req_id","op","payload"}`, 응답은 `{"req_id","ok","data","usage","error"}`다. 투입의 끝은 명시 신호로 알린다.
- 과제 구간에서 state가 바뀌지 않는다는 검사를 둔다. state를 복사해 문항을 묻는 호출을 프로토콜에 두고 장부에 따로 적는다.
- 학습된 것은 기반 선택자와 따로 준다: `--base`는 고정 기반, `--checkpoint <경로>`는 학습된 것. hash는 세션 manifest에 적는다.
- Transformer arm이 adapter를 받는 자리는 backend의 「이름 붙은 low-rank 변화량을 얹는」 호출 하나로 두고, 모델 역할의 두 군도 같은 호출을 쓴다. 문항 배치와 세션 병렬의 동등성 시험은 `tests/contract/`에 둔다.
- 모델 역할의 op(복사해서 묻기, Sleep, store, 변화 보기)는 어댑터의 능력 표시가 있을 때만 받는다.
- OPEN: 문항 배치의 동등성 기준(D-74).
- 시점: 봉투와 필수 op는 계약 task 뒤, 층 S의 실행은 뼈대 task 뒤. 모델 역할은 P1-T07 전에 필요하다.

### C3 장부 한 행의 형식

- 정해진 곳: docs/18 §5·§10.1, docs/21 §3.6·§4.6.
- 모델 연산 한 건이 한 행인 `metrics.jsonl`과 run 한 건이 한 행인 `ledger.tsv`를 둔다. `call_kind`로 종류를 나누고, backward가 섞이는 행에는 forward 수, backward 수, FLOPs 어림을 함께 적는다.
- 구간은 투입, 과제, Sleep(투입에 귀속), 준비(바깥 loop와 적응 arm의 학습. 따로 보고)다. 학습 군의 추가 값(쓰기 step, store 층별 bytes, 적재 지연, 판정의 경우)은 nullable 확장 칸에 둔다.
- 계정에서 나온 값은 추적 파일에 넣지 않는다.
- 보고서는 「답 생성 요청 수」와 「모델 연산 전체 수」를 나란히 낸다. Transformer 방식의 「LLM 호출 수」와 같은 줄에 놓는 값은 「모델 연산 전체 수」다. OPEN: 사용자 확인 전이다(USER 2026-12-02가 정한 다섯 값 가운데 하나의 정의다).
- 시점: schema는 계약 task 뒤. 모델 역할은 P1-T01·T03 전에 필요하다.

### C4 채점을 부르는 방법

- 정해진 곳: docs/18 §3.5, data-spec §8.
- 채점은 runtime과 다른 프로세스다: `fcl-eval score --run-dir … --oracle-dir … --mode …`. runtime은 정답 폴더의 경로를 받지 않는다. 모델 역할 전용 채점은 같은 정답 폴더를 읽는 확장 명령으로 둔다.
- 되묻기 응답 틀의 문구는 `fcl/contracts/`의 상수로 두고, 계약 테스트 하나가 「그 틀로 만든 응답이 보류의 세 범주로 채점된다」를 본다.
- 형식 실패 뒤의 재질문 1회는 학습 군에도 같게 적용하고, 그동안 state를 바꾸지 않으며 장부에 표시한다.
- 시점: 매칭 규칙은 계약 task 뒤, 끝까지 도는 채점은 뼈대 task 뒤. 모델 역할은 P1-T02 전에 필요하다.

### C5 군 어댑터 인터페이스

- 정해진 곳: docs/18 §10.1, docs/21 §8.2.
- 메서드: 능력 표시, 세션 열기, 조각 투입, 투입 끝, 질문(state 불변), 복사해서 묻기, 변화 보기, 저장, 복원, source 철회·교체, Sleep.
- 시험대 역할이 요구하는 것: 모든 호출, 학습 step, store 이동은 주입받은 계량기를 거친다(계량기는 backward, 쓰기 step, store 이동을 받는다). 정답 폴더에 접근하지 않는다. 만든 내용에는 `origin="generated"`를 붙인다. 계약 테스트를 실제 가중치로 통과한다.
- 모델 역할이 요구하는 것: backend는 autograd가 되는 PyTorch 모듈을 넘겨준다(추론 전용 경로로는 모델 역할의 군이 들어올 수 없다). 장치와 dtype은 세션 manifest로 고른다. 은닉 상태와 FFN 활성을 읽을 수 있어야 하고, 변화량이 바뀌면 KV cache를 무효로 한다. 모델 역할이 쓰는 세계에서는 Transformer arm도 같은 backend와 같은 dtype으로 돈다.
- 결정성: 같은 장치·같은 seed의 greedy 재실행에서 출력 token 일치를 기본으로 한다. OPEN: 장치 사이의 허용오차는 실측 뒤 숫자를 채운다.
- 시점: 인터페이스 초안은 뼈대 task 뒤, 계약 테스트 확정은 P0-2의 접점 task 뒤. 모델 역할은 P1-T07 전에 초안이 필요하다.

### C6 그 밖에 모델 역할이 시험대 역할에서 받는 것

| 받는 것 | 준비되는 시점 | 필요한 시점 |
|---|---|---|
| 공용 환경의 최소판(`pyproject.toml`, lock, 원격 인스턴스의 준비·실행·회수 도구). CPU용과 GPU용 torch 변종을 `pyproject.toml` 하나와 lock 하나에 선택 의존으로 묶는다 | 시험대 MVP의 환경 task가 끝날 때 | 첫 확인 실험 전 |
| 기반 선택 실험의 결과 | 시험대 MVP 끝 | P1-T04 전 |
| 생성기와 확장 지점, 세 분할의 정의, 학습용 세계의 재료 | 시험대 MVP 끝 | 확인 실험의 dev 반복 전 |
| 봉인 절차, 누수 점검기, 층 S의 잡음 바닥 | P0-2 끝 | P1-T14 전 |
| 층 S 기준선과 천장 gate 결과 | P0-2 끝 | P1-T23 전 |
| 층 S 회귀 스크립트(UJ0) | P0-2 끝 | P1a 종료 gate 전 |
| 층 R이 돈 세계와 그 결과 | P0-3 끝 | P1-T15 전 |

- P1a의 종료 gate는 P0-2의 끝을 기다리고 P0-3은 기다리지 않는다.
- 공용 환경이 나오기 전에 모델 역할이 시작하면 `experiments/p1/env/`에 임시 환경을 고정해 쓰고, 공용 lock이 나오면 확인 실험의 한 구성을 다시 돌려 같은지 본다.
- 기반 선택 실험의 결과가 늦으면 모델 역할은 후보 둘로 확인 실험의 장난감 세계 부분을 먼저 돌릴 수 있다. 그 부분은 시험대 역할에 기대지 않는다.
- 모델 역할의 phase(P1a, P1b)의 판정용 실행은 모델 역할이 인계 묶음(실행 절차서, arm 설정, checkpoint의 hash, 알려진 한계)을 넘긴 뒤 시험대 역할이 돌린다.

## 4. 순서

1. 시험대 MVP(P0-1)와, P1a의 확인 실험 가운데 시험대에 기대지 않는 부분이 나란히 간다. 실제 가중치를 쓰는 실행은 클라우드(CPU 서버, GPU 인스턴스)에서 한다.
2. 시험대 MVP가 끝나면 모델 역할은 기반 선택 결과, 공용 환경, 생성기, 인터페이스 초안을 받아 P1a의 본 구현으로 간다. 시험대 역할은 P0-2로 간다.
3. P0-2가 끝나면 P1a의 종료 gate(층 S 회귀 포함)를 돌릴 수 있다.
4. P0-3(구독 agent 제품 참고선, D-78은 OPEN)과 P1b는 그 뒤다.

## 5. 열려 있는 것

| 항목 | 무엇 | 언제 닫나 |
|---|---|---|
| C1 | 학습 에피소드·형성 대본·이웃 쌍·짝지은 world의 파일 형식 | P1-T28 전 |
| C2 | 문항 배치의 동등성 기준(D-74) | 첫 실측 뒤 |
| C3 | 「모델 연산 전체 수」를 Transformer의 호출 수와 같은 줄에 놓는 것 | 사용자 확인 |
| C5 | 장치 사이 결정성의 허용오차 숫자 | 층 S의 잡음 바닥 실측 뒤 |
| 역할 | 판정용 실행을 시험대 역할이 돌린다는 읽기 | 사용자 확인 |

## 6. 변경 기록

| 날짜 | 내용 |
|---|---|
| 2026-12-23 | 처음 씀. 두 계획 작성 쪽의 초안(2026-12-08)과 서로의 검토를 합침. 코드 위치 D-23 (a)는 USER 2026-12-23 승인 |

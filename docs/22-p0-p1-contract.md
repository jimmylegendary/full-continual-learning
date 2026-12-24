# 22. P0(시험대) ↔ P1(모델) 계약

> 상태: **PROPOSAL** (2026-12-24). 계약 코드(`fcl/contracts/`)와 계약 시험(`tests/contract/`)이 있고, 판정 경로의 앞부분이 생겼다: runtime(`fcl/runtime/`. 세션, 기록, 저장과 복원, 중단과 이어받기), PyTorch backend, 원격 실행 도구, 세계 생성기의 언어 재료와 잠재 구조(`fcl/bench/data/`). 돌린 것은 host의 소프트웨어 검사까지다: 모델 없는 순수 Python의 시험과, 무작위 초기화 소형 모델(CPU)을 올린 backend와 runtime의 시험(runtime을 실제 자식 프로세스로 띄운 것 포함). 실제 가중치, GPU, 원격 instance, 실제 군의 어댑터, 생성기가 만든 큰 세계는 NOT RUN이다. 독립 검토에서 나온 계약 검사의 빈 곳은 계약 수리에서 닫았고, 검토가 낸 반례를 고친 코드에 다시 돌려 모두 거부되는 것을 확인했다. 계약 코드가 아직 보지 않는 것은 §5의 「계약 검사」 줄에 있다. runtime도 독립 검토를 받았다: 지적을 수리하거나 한계로 적었고, 검토가 낸 반례를 고친 코드에 다시 돌려 확인했다. runtime이 아직 강제하지 않는 것은 §5의 「runtime의 한계」 세 줄에 있다. 판정 경로의 나머지(세계의 조립과 봉인, 실제 군의 어댑터, 채점 명령, 실행기)는 아직 없다. 그 코드가 생기고 독립 검토를 마치기 전에는 판정용 실행을 하지 않는다.
> 근거: USER 2026-12-08의 역할 분배(「melete benchmark : benchmark set 구성 및 update, test」, 「melete : melete main 개발」)와 USER 2026-12-23의 착수 승인. 두 계획([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md), [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md))의 작성 쪽이 각각 낸 초안을 합치고 서로의 검토를 반영했다.
> 핵심과 어긋나면 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md)가 앞선다.

## 한눈에 보기

- 두 역할이 있다. **시험대 역할(P0)**은 benchmark set과 시험을 맡는다: 시험 정보와 과제, 채점, 기준선(Transformer 군의 학습 없는 대조 방식), 실행기(CLI와 runtime), 측정 장부, 판정용 실행. **모델 역할(P1)**은 Melete 본 개발을 맡는다: HOPE(Sleep) 군과 Melete 군, 세 기제, 학습.
- 두 역할은 서로의 코드를 고치지 않는다. 서로에게 필요한 것은 이 문서의 여섯 항목(C1~C6)에 적고, 계약 테스트로 확인한다.
- 판정용 실행(phase의 종료 gate, 봉인 판독)은 시험대 역할이 돌린다. 모델 역할이 만든 군도 시험대 역할이 돌려 판정한다(PROPOSAL, 사용자 확인 전).
- 구현 코드는 이 저장소의 `fcl/` 패키지에 둔다(D-23 (a), USER 2026-12-23 승인).
- **세부의 기준은 코드다.** 이름과 정확한 규칙은 `fcl/contracts/`의 모듈 문서(docstring)가 기준이고, 이 문서는 뜻과 「두 역할이 알아야 틀리지 않게 짓는 것」을 적는다. 뜻을 바꾸려면 이 문서를 먼저 고친다(§1의 1). 근거 문서(docs/18, data-spec)의 가칭 이름이 코드와 다르면 코드의 이름을 쓴다.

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

### 공통: 정규 JSON과 어휘

- 코드: [canon.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/canon.py), [vocab.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/vocab.py), [errors.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/errors.py).
- hash는 정규 JSON(`canonical_json`, `hash_obj`)으로만 내고, 파일은 `json_bytes`로 쓰고 `parse_json`으로 읽는다. 정규 JSON은 수를 십진 문자열로 바꾸므로 수 5와 문자열 "5"의 hash가 같다(data-spec §9.6).
- 값을 잃는 수 표기는 거부한다. 소수점이나 지수가 있는 수는, 읽은 실수를 가장 짧게 다시 적은 값이 파일에 적힌 값과 같아야 읽는다(`0.1`은 읽고 `9007199254740993.0`은 거부한다). 값이 정수인데 실수로는 정확히 담기지 않는 큰 수는 읽기와 정규화가 모두 거부한다(`1e23`). 그래서 큰 수는 정수로 적는다(정수는 크기와 무관하게 정확하다). 쓰기와 읽기는 같은 수를 받는다: `json_bytes`는 값의 어느 자리에든 `parse_json`이 거부할 실수(NaN, 무한대, `1e23` 같은 수)가 있으면 bytes를 내지 않고 거부한다. numpy의 수는 Python 수로 바꿔 넣는다.
- 유니코드 정규화는 하지 않는다. 바이트가 다르면 다른 글자열이다.
- 분량 칸은 셋이고 작은 것부터 `in`, `near`, `over2`다(`vocab.TIERS`). docs/18의 규모 「기준」과 「크게」가 더하는 over4, over8 칸은 계약 코드에 아직 없다. 뜻이 같은 상수(칸, 과제 종류, 읽기 방식, 되묻기 종류, 행 종류, 구간, 능력, 예산 항목, 선택지 수, 문항 id와 sha256의 꼴)는 `vocab.py` 한 곳에 두고 다른 모듈은 그것을 가리킨다.
- 후보 점수(`logprobs_by_option`) 한 벌의 값 규칙도 한 곳(`vocab.check_option_scores`)에 있고, 통신의 응답과 예측 레코드와 PMI 계산이 모두 그것을 부른다: `option_index`는 0부터 4까지 한 번씩, 두 합은 유한한 double로 옮겨지는 수, `n_tokens`는 1 이상 2^53 이하의 정수다.
- 오류는 `ContractError`의 문자열 코드(`errors.ERROR_CODES`)로 낸다.

### C1 시험 정보와 과제의 파일 형식

- 정해진 곳: [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md)의 부록 A와 §6.5, docs/18 §3.3·§3.6·§3.8~§3.9. 코드: [files.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/files.py)(파일 목록과 형식), [seal.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/seal.py).
- `oracle/pieces.jsonl`에 `schema_case`(기존 case), `context_case`, `proper_nouns`, `cue_hard`(기본값 false)를 둔다. 앞의 셋은 생성기가 세계를 만들 때 한 번에 계산한다. 이름 단서를 지운 렌더링과 그 식별 audit은 모델 역할의 확장이 `cue_hard=true`로 만든다.
- 분량 칸의 경계를 파일로 둔다: `learner/cuts.json`(칸마다 조각 수와 유효한 문항 id. 정답 정보 없음). 칸의 경계는 조각 수로 고정한다. 기반별 token 수는 tokenizer 식별자를 붙인 별도 파일에 두고 세계의 hash에 넣지 않는다.
- 세계의 manifest는 `world_manifest.json`, 봉인 파일은 `seal_manifest.json`, run의 manifest는 `manifest.json`으로 이름을 나눈다. 생성 모드와 선택 모드의 문항 파일을 나눈다.
- 학습용 세계의 재료(이름 집합, 문장 틀, seed 범위, 분할 사이의 중복 검사에 쓰는 hash 목록)는 생성기가 내준다. 세 분할이 겹치지 않는다는 검사는 한 곳(시험대 역할의 누수 점검기)에 있어야 한다. 모델 역할은 그것을 읽어 학습 에피소드의 구성만 만든다. 학습기는 학습용 분할의 정답만 읽고, runtime은 어떤 정답 경로도 받지 않는다.
- **폴더 검사.** `validate_world_dir`는 형식, 파일 사이의 id와 순서, hash와 함께 다음을 본다: 칸마다의 정답이 그 문항의 선택지에 있는가, 어느 칸에서도 묻지 않는 문항, 문항이 하나도 없는 세계, `u1-near`와 `u2`의 `nearest`(반드시 있다. `u1-far`와 `u4`에는 없다), 조각 표지 `open`(세계의 첫 조각에만)과 `session_aligned`(경계 표지가 있고 세션의 첫 조각). 정답 파일을 읽으므로 runtime에서 부르지 않는다.
- **이름의 검사.** 문항이 쓰는 이름은 그 세계의 이름과 글자 그대로 견준다. 값 영역이 사람 이름인 문항의 선택지(보류 선택지 제외)는 `files.world_names(world)["person"]`에 있어야 한다. `nearest.name`은 `vocab.NEAREST_NAME_KINDS`가 그 `kind`에 허용하는 종류의 이름이어야 한다(개체는 사람·장소·사물, context와 cell은 장소). 채점은 대소문자를 가리지 않고 견주므로 대소문자만 다른 두 선택지는 같은 답이고, 문항 레코드의 검사가 그런 문항을 거부한다.
- **폴더 검사가 보지 않는 것(생성기의 감사 몫).** 근거가 정답을 정하는가, 칸 안에 근거가 다 들어 있는가, band가 맞는가, 되묻기 문항의 (family, 값 영역)이 `vocab.SUBTYPES`의 꼴인가, `nearest.kind`가 하위유형과 맞는가, `nearest.name`이 실제로 가장 가까운 후보인가.
- 문항은 모든 근거 문장과 revise의 모든 수정 문장이 든 칸에서만 유효하다(data-spec §5.8). 그래서 생성기가 만든 세계에서는 한 문항의 정답이 유효한 칸 사이에서 같다(예시 세계 둘 다 그렇다). 파일 형식(`gold_by_cell`)과 계약 코드는 칸마다 다른 정답도 받고 그때의 선택지 유형을 칸별로 주지만(`ItemRecord.option_types_in`), 이것은 형식의 일반성이지 지금 생성 규칙이 쓰는 길이 아니다. 유효한 칸이 §5.8대로인지는 생성기의 감사가 본다(`validate_world_dir`는 보지 않는다).
- 한 칸에서 물을 문항의 집합은 `files.cell_item_ids(items, rendering, tier)`가 준다. **물을 문항이 없는 칸은 그 run의 칸이 아니다.** 채점의 결과 레코드는 그런 칸을 싣지 않고, 장부는 투입만 있고 과제가 없는 칸을 끝난 run으로 받지 않는다. 그래서 실행 설정의 칸 목록은 물을 문항이 있는 칸만 담는다. 그 칸까지의 조각은 다음 칸의 투입에 든다.
- 순서와 id: `seq`는 세션마다 1부터 하나씩 늘고 한 세션은 이어져 있다. `piece_id`는 두 렌더링을 통틀어 겹치지 않는다. 문항 파일 셋(gen, choice, `oracle/items.jsonl`)의 순서가 같고, 조각 표지는 렌더링마다 stream의 순서를 따른다.
- 문서 조각의 표지는 문단에서 나온다: case는 가장 높은 것, `context`·`schema`·`family`는 모두 같으면 그 값이고 다르면 null, `boundary`는 none이 아닌 첫 문단의 것이다. 앞에 나온 context로 돌아가면 `return`, 처음 여는 context로 넘어가면 `switch`다.
- 값이 사람 이름인 문항의 값 영역은 `files.world_names(world)["person"]`이다. 투입에 나오는 이름만 들고 질문에만 나오는 새 이름은 들지 않는다.
- `learner/`는 닫힌 목록이다. 파일을 더하려면 이 계약을 먼저 고친다. `oracle/`과 최상위에는 더할 수 있고 세계 hash에 든다. 세계 hash(`files.world_hash`)에서 빠지는 것은 `world_manifest.json`과 `token_counts.*.json`뿐이다.
- `split_materials.json`은 세계 폴더 밖의 파일이고 읽기·쓰기 함수가 검사한다: train에는 F3이 없고, sealed의 seed 범위는 빈 목록이다(seed가 봉인에서 나온다).
- sealed 세계의 manifest 검사는 seed가 거기 적힌 봉인 hash에서 나왔는지만 본다. sealed 분할을 만들거나 읽는 코드는 `seal.verify_seal`을 직접 부르고, 기대 hash(사전 명세 본문의 정규 JSON hash)는 봉인 파일이 아닌 곳에서 가져온다. 봉인 파일과 기대 hash가 서로 맞는 것만으로는 그 세계가 그 봉인에서 나왔다고 할 수 없다(세계 hash는 `world_manifest.json`을 빼고 센다). 그래서 sealed 세계를 읽는 진입점은 확인한 봉인을 세계 manifest의 봉인 hash와 견주고(`seal.check_world_seal`), 채점은 run manifest의 봉인 hash, 분할, world_seed도 세계 manifest와 견준다. 봉인 인자를 받지 않는 명령은 sealed 세계를 열지 않는다. 그 함수는 코드에 있고, 그것을 부르는 진입점(채점 명령과 실행기)은 아직 없다.
- OPEN: 학습 에피소드, 형성 대본, 이웃 쌍, 짝지은 world의 파일 이름과 형식. 모델 역할이 제안하고 시험대 역할이 생성기의 확장 지점으로 받는다.
- 시점: schema는 시험대 MVP의 계약 task 뒤, 실제 생성은 생성기 task 뒤. 모델 역할은 확인 실험의 dev 반복과 P1-T06·T28 전에 필요하다.

### C2 대조 방식을 실행하는 인터페이스

- 정해진 곳: docs/18 §2.4·§4, docs/21 §8.1. 코드: [protocol.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/protocol.py)(봉투, op마다의 형식, 전이표), [registry.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/registry.py).
- runtime과의 통신은 stdio JSON-lines다. 요청은 `{"req_id","op","payload"}`, 응답은 `{"req_id","ok","data","usage","error"}`다. 투입의 끝은 명시 신호(`end_feed`)로 알린다. 줄의 경계는 byte `\n` 하나이므로 binary 스트림으로 읽는다.
- op는 16개, 상태는 셋(`before_session`, `feed_open`, `feed_closed`)이다. 어느 상태에서 어느 op를 받고 어디로 가는지는 코드가 표(`TRANSITIONS`, `REOPEN_TRANSITIONS`)로 갖고 `next_state`가 답한다. 실패한 요청은 상태를 바꾸지 않는다.
- runtime(`fcl/runtime/`)이 지금 처리하는 op는 열셋이다: `session_start`, `models_check`, `status`, `shutdown`, `experience_add`, `end_feed`, `ask`, `task_batch`, `save`, `restore`, `source_retract`, `source_replace`, `diff`. `fork_probe`, `sleep`, `store`는 군의 능력 표시와 상관없이 UNSUPPORTED_OP다. 그래서 `session_start`와 `status` 응답의 능력 목록은 군이 표시한 것에서 그 셋을 뺀 것이고, 상태 전이도 그 목록으로 판단한다. `diff`는 군이 준 것을 그대로 싣고 장부에 남기는 것이 없으며 state를 바꾸지 않아야 한다(아래 「state digest를 견주는 자리」). 세션 중의 `models_check`는 backend를 하나 더 열지 않고 세션의 backend가 말하는 것으로 답한다: 요청에서 생략한 항목은 세션의 것으로 보고, 다른 장치·context·모델·revision은 거부한다.
- 능력 표시의 이름은 `fork_probe`, `sleep`, `store`, `diff`, `reopen_feed`다(`vocab.CAPABILITIES`).
- **투입이 닫힌 뒤 다시 넣는 길.** state를 바꾸는 op(`experience_add`, `source_retract`, `source_replace`, `sleep`, `store`, `restore`)의 payload에 `reopen: true`가 있고 어댑터가 `reopen_feed`를 표시해야 한다. 하나라도 없으면 FEED_CLOSED다. 받으면 투입이 다시 열리므로 과제 전에 `end_feed`를 다시 보낸다. 같은 run이 칸 여럿을 이을 때 다음 칸의 투입이 이 길로 온다. 그래서 칸이 둘 이상인 run을 도는 군은 `reopen_feed`를 표시한다(시험대 MVP의 Transformer arm 둘도 표시한다. 표시가 없는데 칸이 둘 이상이면 runtime이 세션을 열 때 UNSUPPORTED_OP로 거부한다). `store`는 조회(`ls`, `show`)도 이 규칙을 따른다.
- **새 조각 없이 칸을 넘기는 길.** 연이은 두 칸의 누적 조각 수가 같으면 다음 칸까지 넣을 조각이 없다. 요청에는 칸이 실리지 않으므로 runtime은 받은 조각 수만으로 이 경계를 알 수 없다. 그래서 투입이 닫힌 상태에서 `reopen: true`인 `end_feed` 하나로 칸을 넘긴다. 어댑터가 `reopen_feed`를 표시해야 하고, state는 바뀌지 않으며, 상태는 투입 닫힘 그대로다. runtime은 그 칸의 빈 투입 구간을 열고 닫는다(C3). 칸을 잇는 요청의 차례는 arm을 가리지 않는다: 새 조각이 있으면 `experience_add` 뒤 `end_feed`, 없으면 이 요청 하나다.
- `restore` 뒤의 상태는 저장할 때와 무관하게 투입 열림이다. `reopen_feed`가 없는 군에서 과제 뒤에 철회하려면 run을 중단하고(아래 「중단과 이어받기」) 이어받은 세션에서 `session_start` → `restore` → `source_retract` → `end_feed` → 과제의 순서로 간다. 같은 세션에서는 길이 없다(FEED_CLOSED).
- **저장과 복원.** `save`는 군의 state를 상태 폴더의 새 판으로 적는다. 새 판의 파일과 저장본의 기록(bundle manifest)을 임시 이름으로 쓰고 fsync한 뒤 이름을 바꾸므로, 저장하다 프로세스가 죽어도 앞의 저장본은 그대로 읽힌다(남은 임시 폴더는 읽히지 않고, 치우지는 않는다). 기록에는 run id, 지금 유효한 조각의 root ID, state digest와 크기, 세션이 어디까지 왔는지(칸, 받은 조각 수, 그 칸의 투입이 끝났는지, 원천 장부의 줄 수), 만든 조건(기반의 revision과 파일 hash, tokenizer, 군과 arm, arm 설정의 hash, 장치, 렌더링, 칸 목록)이 실린다. `restore`는 파일마다의 sha256을 기록과 견주고(다르면 LEDGER_MISMATCH), 만든 조건을 지금 세션의 것과 견준다(기반이 다르면 REVISION_MISMATCH, arm이나 장치나 칸 목록이 다르면 BAD_REQUEST). 복원한 state의 digest가 기록의 값과 다르면 INTERNAL이다. 군의 `restore`가 예외로 끝나면 코드가 무엇이든(BUDGET_EXCEEDED여도) 세션이 끝난다: 어디까지 되돌렸는지 알 수 없기 때문이다. 응답은 군이 올린 코드 그대로이고 그 뒤로 `status`와 `shutdown`만 받으며, 중단하지 않고 `DONE`이 INVALID다(이유 `restore failed with <코드>`). 원천 장부는 그 요청 앞 그대로다. 군이 돌아온 뒤 runtime이 크기를 적다가 상한을 넘긴 복원은 다르다: 응답은 BUDGET_EXCEEDED지만 state는 저장본의 것이고 세션은 끝나지 않는다. 이어받은 세션의 첫 복원이 예외로 끝나면 그 세션은 끝나고 run은 중단된 그대로다(다음 프로세스가 잇는다). 다른 칸의 저장본으로는 되돌리지 못한다(BAD_REQUEST). 모든 `restore`는 군을 부르기 전에 다섯을 더 본다: 저장본의 run id가 이 run의 것인가, 저장본이 적은 원천 장부의 줄 수가 지금 장부의 줄 수를 넘지 않는가, 원천 장부를 그 줄까지 다시 읽어 낸 유효한 root의 목록(순서까지)과 받은 조각 수가 저장본의 것과 같은가, 원천 장부의 파일이 세션이 쓴 그대로인가, 이 run이 그 이름으로 마지막에 저장한 저장본인가(저장본 기록의 sha256으로 견준다. 이어받은 세션은 그 값을 `events.jsonl`의 `save`와 `suspend`에서 읽는다). 다르면 LEDGER_MISMATCH이고 state, 세션, 파일은 요청 앞 그대로이며 세션은 이어진다(이어받은 세션의 첫 복원이 거부되면 run은 중단된 그대로다). 복원 뒤에는 투입을 끝낸 저장본이어도 `end_feed`를 지나야 질문을 받는다(그 `end_feed`는 state를 바꾸지 않아야 한다. C5). 새 판의 번호는 세션이 아는 가장 큰 번호의 다음 수다. 아는 번호는 스스로 낸 것(실패한 저장의 것도), 열 때와 저장할 때 상태 폴더에 있는 판 폴더(임시 폴더 포함)와 모든 저장본의 기록이 가리키는 것, 읽은 저장본의 것이다. 저장본의 기록이 제자리에 놓이기 전에 실패한 `save`는 앞의 저장본과 판을 그대로 두고, 그것만으로 run이 INVALID가 되지 않는다. 놓인 뒤에 실패한 저장은 INTERNAL이고 저장한 것으로 치지 않는다: `save` 이벤트가 없고 그 저장본으로 복원할 수 없으며, 세션은 이어지지만 `DONE`이 INVALID다. 같은 이름으로 다시 저장하면 옛 판의 폴더를 지운다. 옛 기록이 그 이름과 이 run의 것이고 다른 기록이 그 판을 가리키지 않을 때만이고, 저장이 끝나지 않았거나 읽을 수 없는 기록이 하나라도 있으면 남긴다. 방금 게시한 판의 폴더는 어떤 경우에도 지우지 않는다(판의 번호는 저장할 때 읽힌 기록들의 것보다 클 뿐이어서, 그때 읽지 못한 기록이 같은 번호를 가리키고 있었을 수 있다). 원천 장부의 파일이 세션이 쓴 그대로인지는 네 자리에서 다시 읽어 본다: 저장 앞, 복원 앞, 중단 앞, 닫을 때(설정과 상관없이, 저장한 적이 없어도). 다르면 저장과 복원은 LEDGER_MISMATCH이고 run은 INVALID로 끝난다(첫 복원을 기다리는 이어받은 세션은 거부만 한다). 복원은 원천 장부도 저장할 때의 줄 수로 되돌리므로 저장 뒤의 철회와 교체도 함께 되돌려진다(감독의 읽기: 저장본은 그때의 state다. 철회를 남기려면 철회 뒤에 다시 저장한다). 전원이 끊기는 경우의 내구성과 네트워크 파일 시스템은 NOT RUN이다.
- **상태 폴더의 잠금.** 세션은 상태 폴더를 열 때 잠근다(`flock`. 같은 host의 프로세스 사이에서만 뜻이 있다). 두 번째로 여는 세션은 기다리지 않고 STATE_LOCKED를 받는다. 조각을 받은 적이 있는 상태 폴더는 새 run에 줄 수 없고(BAD_REQUEST), 중단한 run을 이어받는 세션만 그 폴더를 다시 연다. 응답을 돌려주기 전에 실패한 `session_start`는(manifest를 봉인한 뒤여도) 그 시작이 run 폴더와 상태 폴더에 만든 것을 지우고 잠금을 푼다. 있던 것은 그대로 두고, 지우지 못한 것과 그 시작이 새로 만든 위쪽 폴더는 남는다. 이어받다 실패한 시작은 잠금만 풀고 아무것도 지우지 않는다. 새 run을 봉인할 때 run 폴더에 `manifest.json`이나 `events.jsonl`이 이미 있으면(군이 여는 중에 만든 것이고 비어 있어도 같다) 그 시작은 BAD_REQUEST다: 있던 파일에 아무것도 덧붙이지 않는다. `metrics.jsonl`, `outputs`, `DONE`이 이미 있으면 그 시작은 INTERNAL로 실패한다. 어느 경우든 있던 것은 bytes까지 그대로다. 기록 파일의 이름이 아닌 것은 시작을 막지 않는다.
- **중단과 이어받기.** 실행 설정의 `on_shutdown`이 `suspend`이면 `shutdown`은 run을 끝내지 않고 중단한다: 지금 state의 저장본을 남기고(마지막 저장본이 지금 state의 것이면 그것을 쓴다), 끝나지 않은 장부의 자기 점검을 지나면 마지막 이벤트로 `suspend`를 적는다. 그 이벤트는 manifest, `metrics.jsonl`, `outputs/`의 세 파일(예측, 원시 출력, 다시 물은 답), 그 줄 앞까지의 `events.jsonl`, 원천 장부, 저장본 기록의 sha256과 메모리에 올린 기반 가중치의 hash를 싣는다. `DONE`은 없고 종료 코드는 0이다. 자기 점검이 어긋나거나 이미 INVALID의 까닭이 있는 run은 중단하지 않고 `DONE` INVALID로 끝낸다(그 점검이 찾은 것은 닫는 점검이 다시 찾지 못해도 이유에 남는다). 같은 run 폴더와 상태 폴더로 `session_start`를 다시 보내면 이어받는다: runtime은 지금의 요청·설정·모델·코드로 만든 manifest를 봉인한 것과 견주고(`environment`만 빼고 전부. 모델이 다르면 REVISION_MISMATCH, 나머지는 BAD_REQUEST), 위의 hash를 견준다(기록이 다르거나, 그 hash들과 `tier`, `snapshot`, `state_digest` 가운데 하나라도 중단 이벤트에 없거나 null이면 LEDGER_MISMATCH, 가중치가 다르면 REVISION_MISMATCH이고 run 폴더와 상태 폴더의 byte를 바꾸지 않는다). `events.jsonl`의 hash는 중단 이벤트의 줄 앞까지의 것이라 그 줄 자신을 덮지 못하므로 둘을 더 본다: 그 줄이 줄바꿈으로 끝나는가(끝나지 않으면 이은 뒤의 이벤트가 그 줄에 붙는다), 그 이벤트의 `tier`와 `state_digest`가 sha256으로 확인한 저장본의 기록과 같은가. 아니면 LEDGER_MISMATCH이고 아무것도 쓰지 않으며 run은 중단된 그대로다. 이로써 이을 때 쓰는 값 열둘은 모두 파일, 저장본, 가중치와 견주어진다. 값을 서로 맞춰 고친 줄은 잡지 못한다(§5의 「runtime의 한계」). 이어받은 세션의 첫 요청은 그 저장본의 `restore`여야 하고(다른 요청은 BAD_REQUEST), 그 전에는 run 폴더에 아무것도 쓰지 않는다(이어받지 못하고 끝나면 run은 중단된 그대로이고, 그 프로세스가 쓴 시간은 장부에 없다). 이어받은 프로세스는 새 `clock_id`로 구간을 잇고 `call_index`와 문항을 물은 횟수를 이어받는다. 상한을 넘긴 채 중단된 run을 이어받으면 `restore`는 일을 하고 BUDGET_EXCEEDED로 답한다(그 뒤의 요청은 거부되고 run은 닫을 수 있다). `on_shutdown`은 견주지 않는다(이어받은 세션이 끝낼지 다시 중단할지를 고른다). `DONE`이 있는 run 폴더와 마지막 이벤트가 `suspend`가 아닌 run 폴더는 이어받지 못한다(BAD_REQUEST). run manifest가 세션의 장치(`execution.device`. 요청의 글자 그대로)와 읽기 방식을 싣고 있으므로 다른 장치나 다른 읽기 방식으로는 이어받지 못한다. 이 형식이 들어가기 전에 중단한 run은 이어받지 못한다(실제 run은 아직 없다).
- **runtime이 막으려는 것의 범위.** 군 저자와 운영자의 실수, 사고, 저장 장치의 일시적 실패는 범위 안이고, 일부러 계량을 피하거나 기록을 바꾸는 것은 범위 밖이다. 원칙은 「알 수 없으면 정상으로 끝내지 않는다」다.
- **닫을 때 다시 보는 것.** `shutdown`은 run 폴더에 무엇을 쓰기 앞에 `manifest.json`이 봉인한 것과 같은지, `events.jsonl`, `metrics.jsonl`, `outputs/`의 세 파일이 일반 파일로 있는지 본다(link와 폴더는 없는 것과 같다). 예측 파일을 뺀 네 파일은 내용도 본다: 쓴 줄을 파일마다 이어 hash해 두고 다시 읽은 파일과 견준다. 원천 장부의 파일도 그때 본다(「저장과 복원」). 그 뒤에 장부의 자기 점검(C3)을 하고, 메모리에 올린 기반 가중치의 hash를 세션을 연 때의 값과 견준다(docs/18 KS-04. 재지 못해도 까닭이다). 중단 설정이면 그 앞에 이어받을 저장본을 다시 읽는다. 어느 것이든 어긋나면 중단하지 않고 `DONE`이 INVALID이며 이유가 그것을 말한다. 기록의 줄을 하나라도 쓰지 못한 run과, 세계가 있는 run을 투입을 끝내지 않은 채 닫은 것도 INVALID다(투입을 끝내지 않은 run의 중단은 된다. 그 run은 이어받아 복원한 뒤 `end_feed`를 보내야 OK로 닫힌다). 투입이 끝났는가는 값 하나이고 저장본의 `feed_ended`가 그것이다: 새 조각을 넣거나 철회·교체하는 요청이 군을 부르기 앞에 거짓이 되어 그 요청이 실패해도 거짓으로 남고, `end_feed`가 투입 구간을 닫을 때 참이 되며(그때의 크기가 상한을 넘겨도 그렇다), 복원하면 저장본의 값이 된다. 이유가 여럿이고 예산도 넘겼으면 예산이 맨 앞에 온다(이유의 글은 512자에서 잘리고, 어긋난 것을 모두 싣지 않을 수 있다). 끝 이벤트나 중단 이벤트를 쓸 수 없으면 `shutdown`이 오류이고 `DONE`이 없다. 예측 파일은 과제 구간을 닫을 때와 run을 닫을 때 통째로 다시 쓰므로 내용을 보지 않는다.
- 요청과 응답은 만든 뒤 바뀌지 않는다. 만들 때 검사해 독립 사본을 갖고, `encode_line`이 보내기 직전에 다시 검사한다. 어느 payload에도 정답이나 정답 폴더의 자리가 없다. runtime을 띄우는 명령의 `--config`는 설정 파일의 경로나 그 link를 푼 경로에 `oracle`이라는 성분이 있으면 파일을 열지 않고 종료 코드 2로 끝난다(이름이 `oracle.json`인 파일은 읽는다. 상대 경로도 받지 않는다).
- 응답은 요청과 대조한다(`Response.from_record(record, request)`): `req_id`, 묶음 답의 문항 id와 순서, 선택지 점수(`choice-pmi`에만 있고, 그 방식에서는 불가가 아닌 답마다 있다), 투입한 조각마다의 root ID와 순서, 철회·교체한 root ID, `session_start`의 군·arm·장치, `save`와 `restore`의 저장본 이름(이름을 생략한 요청에는 runtime이 정한 저장본으로 답한다), `models_check`의 모델 id와 요청이 고정한 revision(`base`가 `local:<id>@<revision>`일 때). 요청의 내용과 맞지 않는 성공 응답은 성공이 아니다.
- 모델의 자리도 대조한다: `session_start` 응답의 `dtype`, `served_w`, 모델 id, 요청이 고정한 revision. `models_check` 응답의 장치, `dtype`, `served_w`(요청이 그 값을 줬을 때). 그래서 runtime은 요청받은 자리에 모델을 올리지 못하면 다른 값으로 성공을 답하지 않고 오류를 낸다.
- `usage`는 그 요청이 쓴 양이고 `state_bytes`만 끝난 때의 크기다. 정본은 장부다.
- **state digest를 견주는 자리.** state를 바꾸는 군의 호출(`feed_piece`, `retract_source`, `replace_source`, `restore`, 투입이 끝나지 않은 때의 `end_feed`)이 없으면 state는 그대로여야 한다. 과제 구간에는 그런 호출이 없다. runtime은 마지막으로 잰 digest와 그 뒤로 그런 호출을 불렀는지를 알고, 부르지 않았으면 다음 자리에서 다시 잰 값이 마지막 값과 같은지 본다: 과제 구간을 연 뒤와 닫을 때, 질문마다(묶음 안의 문항마다도) 군의 `ask` 앞과 뒤, 투입 구간을 연 뒤(군을 부르기 앞이고 원천 장부에 줄을 쓰기 앞), 이미 열린 투입 구간에서 조각, 철회, 교체, 복원, `end_feed`를 받았을 때(역시 군을 부르기 앞이고 원천 장부에 줄을 쓰기 앞이다. 마지막 값이 지금의 것일 때만 잰다: 그 구간에서 `save`, `diff`, 철회, 교체, 복원이 잰 뒤 처음 오는 요청이 그렇다), 투입 구간을 연 채 `shutdown`으로 닫을 때, `save`와 `diff`의 앞과 뒤, 넣은 것 없이 받은 `end_feed`의 바로 앞(그 `end_feed`가 바꾼 것은 INTERNAL이다. C5), 중단할 저장본을 고를 때. 조각을 넣은 뒤에는 견줄 값이 없으므로 조각마다 재지는 않고, 이미 유효한 조각만 받아 군을 부르지 않는 요청에서도 재지 않는다(§5의 「runtime의 한계」). 다르면 STATE_MUTATED다: `state-mutated` 이벤트를 남기고(쓰지 못해도 세션은 끝난다) 그 뒤로 `status`와 `shutdown`만 받으며, 중단하지 않고 `DONE`이 INVALID다. 재지 못하면 그 이벤트 없이 INTERNAL로 똑같이 끝난다. 질문의 앞에서 다르면 그 질문은 군에 가지 않고 세지 않는다. `save`와 `diff`의 뒤에는 그 호출이 예외로 끝났어도 재고, 다르거나 재지 못하면 그 예외보다 이것이 앞선다. state를 바꾼 `save`의 저장본은 남지 않고 상태 폴더의 저장본과 판은 요청 앞 그대로다. 군의 `ask`, `save`, `diff`가 스스로 올린 STATE_MUTATED는 digest가 그대로면 그 요청의 실패일 뿐이다. `status`가 싣는 digest는 견주지 않는다.
- 답하지 못한 질문(군의 `ask`가 예외를 냈거나 돌려준 답이 프로토콜의 형식에 맞지 않은 것)은 `asked` 이벤트 바로 뒤에 `ask-failed` 이벤트(칸, 문항, 오류 코드)를 남기고 세션은 이어진다. 그것만으로 run이 INVALID가 되지 않는다(빠진 답은 채점이 문항과 견주어 본다). 상한을 넘긴 질문과 세션을 끝낸 질문(digest가 다름, digest를 재지 못함, `autograd` 블록을 연 채 끝남)에는 그 이벤트가 없다. state를 복사해 문항을 묻는 호출(`fork_probe`)을 프로토콜에 두고 장부에 `probe=true`로 따로 적는다. 이 행은 「답 생성 요청 수」에는 세지 않고 「모델 연산 전체 수」와 예산에는 센다.
- 학습된 것은 기반 선택자와 따로 준다: `--base`는 고정 기반, `--checkpoint <경로>`는 학습된 것. hash는 세션 manifest에 적는다.
- Transformer arm이 adapter를 받는 자리는 backend의 「이름 붙은 low-rank 변화량을 얹는」 호출 하나로 두고, 모델 역할의 두 군도 같은 호출을 쓴다. 문항 배치와 세션 병렬의 동등성 시험은 `tests/contract/`에 둔다.
- 모델 역할의 op(복사해서 묻기, Sleep, store, 변화 보기)는 어댑터의 능력 표시가 있을 때만 받는다.
- 모델 역할은 등록표에 줄을 더해 들어온다: `GROUP_ADAPTERS`(군), `ARMS`(arm), `COMMANDS`(하위 명령). 모르는 이름은 BAD_REQUEST이고, 이름은 있지만 아직 없는 것은 GROUP_NOT_AVAILABLE이나 ARM_NOT_AVAILABLE이다.
- OPEN: 문항 배치의 동등성 기준(D-74).
- 시점: 봉투와 필수 op는 계약 task 뒤, 층 S의 실행은 뼈대 task 뒤. 모델 역할은 P1-T07 전에 필요하다.

### C3 장부 한 행의 형식

- 정해진 곳: docs/18 §5·§10.1, docs/21 §3.6·§4.6. 코드: [ledger.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/ledger.py), [meter.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/meter.py), [clock.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/clock.py), [budget.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/budget.py).
- **run**은 (세계, arm, 렌더링, 모델) 하나의 실행이고 칸 여럿을 작은 것부터 잇는다. 칸의 경계마다 그 칸의 문항을 묻고 다음 칸의 경계까지 더 넣는다. run마다 `metrics.jsonl` 하나, 채점 결과 하나, `ledger.tsv` 한 줄이다.
- `metrics.jsonl`의 행은 `row_type`으로 다섯이다. 행을 만드는 곳은 아래 표뿐이다(메서드 한 번이 행 하나). 계량기의 인터페이스 `Meter`는 `adapter.py`에, 그 구현 `MeterRecorder`는 `meter.py`에 있다.

| 행 | 무엇 | 만드는 것 | 부르는 쪽 |
|---|---|---|---|
| `call` | 모델 연산, 임베딩, 도구 호출 한 건 | `Meter.call`(도구 호출은 받지 않는다), `Meter.tool_call`(`call_kind`가 tool, 내역은 `ext`) | backend, 도구 호출은 군 |
| `segment` | 닫힌 구간 하나의 칸, wall, 입력 수 | `SegmentClock.close`(계량기가 아니라 시계) | runtime |
| `state` | state의 크기 | `Meter.state` | runtime |
| `store` | store 항목의 층 이동 | `Meter.store_move` | 군 |
| `write` | 파라미터나 변화량을 고친 횟수 | `Meter.write_step` | 군 |

- 호출 행의 규칙은 적을 때와 읽을 때 모두 본다(`check_row`). 도구 호출의 행은 token 칸이 모두 0이고 `ext`에 도구 이름, 인자와 결과의 bytes, 거부 여부가 있다. 과제 구간에서 probe가 아닌 `loglik` 행에는 문항 id가 있다(「답 생성 요청 수」가 문항의 묶음을 센다). 종류를 잘못 적은 행이 호출 수와 token의 상한을 피하지 못하게 하려는 것이다.
- **물은 차례(`ask_index`).** 과제 구간의 call 행에는 그 (문항, 칸)을 물은 차례가 실린다. 1부터이고, 프로세스를 넘어(중단과 이어받기) 이어지며, 다음 칸에서는 1부터 다시 센다. 계약에서는 선택 자리이고 runtime은 과제 구간의 모든 call 행에 싣는다. 「답 생성 요청 수」는 과제 구간의 probe가 아닌 `generate` 행마다 하나, `loglik` 행은 묶음마다 하나다: 이 자리가 있으면 (칸, 문항, 물은 차례, 재질문 번호)가 한 묶음이고, 없으면 (구간, 문항, 재질문 번호)가 한 묶음이다. 과제 구간의 입력 수(`segment` 행의 `n_inputs`, `segment-close` 이벤트의 `count`)는 그 칸에서 처음 물은 문항의 수다: 다시 물은 문항은 들지 않고, 답하지 못한 질문과 모델을 부르지 않은 질문도 군에 물었으면 든다. 그래서 칸의 합은 그 칸에서 물은 서로 다른 문항의 수이고, 어디서 끊어 이어도 같다.
- 다섯 행 모두 구간을 `(clock_id, segment_seq)`로 가리킨다. `clock_id`는 프로세스마다 새로 생기고, `segment_seq`는 시계마다 1부터 구간을 열 때마다 하나씩 는다. 칸(`tier`)은 `segment` 행에만 있고 다른 행은 자기 구간을 따라간다. 투입과 Sleep의 칸은 그 투입이 향하는 다음 과제의 칸이고 준비의 칸은 null이다. 칸은 파일 순서로 뒤로 가지 않는다. 같은 칸에 다시 투입할 때(철회·교체)만 시계의 `reopen_feed()`로 밝힌다.
- 칸은 프로토콜의 요청에 싣지 않는다. 실행기가 runtime에 주는 실행 설정이 렌더링과 칸 목록(작은 것부터, 칸마다 그 칸까지의 누적 조각 수)을 갖고, runtime은 받은 조각 수로 칸의 경계를 안다. 세계 없이 사용자가 바로 넣는 세션의 칸은 `in` 하나다. runtime은 받은 서로 다른 조각의 수로 칸의 경계를 보고(철회해도 줄지 않는다), 경계를 넘는 투입과 조각이 모자란 채의 `end_feed`를 거부한다. 교체로 빠진 옛 조각은 가득 찬 칸에 다시 들어가지 못한다. 철회한 조각을 다시 넣는 것은 막지 않는다(넣은 조각이 그 세계의 stream과 같은지는 채점이 본다. 채점 명령과 함께 만든다).
- **run의 읽기 방식.** 한 run은 읽기 방식 하나로 돈다(`gen`, `choice-gen`, `choice-pmi`). run은 (세계, arm, 렌더링, 모델, 읽기 방식) 하나의 실행이다. 예측 레코드에는 방식을 적는 자리가 없고 `gen`과 `choice-gen`의 예측은 꼴이 같으므로, 방식은 실행 설정으로 주어 run manifest에 봉인한다. runtime은 봉인된 방식과 다른 방식의 `ask`와 `task_batch`를 거부하고(`BAD_REQUEST`), 채점은 인자의 방식이 봉인된 값과 같은지 본다. 설정에 방식이 없는 run은 방식을 묶지 않고 채점에서 INVALID다. runtime 쪽은 코드에 있다: 실행 설정의 선택 key `readout_mode`가 run manifest의 `execution.readout_mode`에 봉인되고, 다른 방식의 요청은 과제 구간을 열기 전에 거부되며, 이어받을 때 한쪽에만 있어도 BAD_REQUEST다. 채점 쪽의 대조는 채점 명령과 함께 만든다.
- `call_index`는 run 전체에서 1부터 빠짐없이 센다. 재시작한 프로세스는 다음 번호를 이어받는다(`MeterRecorder`의 `next_call_index`).
- 투입 구간의 `state` 행은 입력마다 꼭 하나다(`input_index`가 1부터 이어진다). 투입 구간에서 입력 하나의 것이 아닌 크기(투입이 끝난 뒤, 철회·교체·복원으로 다시 만든 뒤)는 `input_index`, `root_id`, `piece_id`가 모두 null인 `state` 행으로 싣는다. 이 행은 수에 제한이 없고 입력 수와의 대조에 들지 않으며 예산의 최댓값과 끝값에는 든다. 그래서 `state_bytes`의 초과는 장부만으로 판정된다. 이 행이 빠진 것은 완전성 검사로 알 수 없다. 다른 구간의 `state` 행은 `input_index`가 null이다. 넣을 조각이 없는 칸도 과제 앞에 빈 투입 구간을 열고 닫는다.
- `call_kind`로 종류를 나누고, backward가 섞이는 행에는 forward 수, backward 수, FLOPs 어림을 함께 적는다. 「모델 연산 전체 수」는 행의 수다. `Backend.autograd` 블록 하나는 안의 forward가 몇 번이든 한 행이다. backward가 섞인 행의 어림은 F(모든 forward) + 2 × F(gradient를 켠 forward) × max(1, backward 수 ÷ gradient를 켠 forward 수)이다(`ledger.estimate_autograd_tflop`. F는 출력 token 0의 `estimate_tflop`). 2는 관례값이고 잰 값이 아니다. gradient를 끈 forward에는 backward의 몫이 없다. 「gradient를 켠 forward」는 들어갈 때 gradient가 켜져 있던 것이다. backward가 있는데 그런 forward가 없으면 블록의 forward 전부로 잡는다(많게 잡는 위쪽 어림). 그런 forward가 하나라도 있으면 군의 hook 안에서만 gradient를 켠 forward의 backward 몫은 빠진다(이때는 위쪽 어림이 아니다). 블록 안에서 앞 forward의 KV cache를 준 forward의 논리 입력은 (cache의 길이 + 새 길이) × batch의 줄 수이고, `tokens_in_logical`, 예산의 `tokens_in`, 원시 출력의 줄, FLOPs 어림이 이 값을 쓴다(다시 계산하지 않은 token까지 센 위쪽 어림이다). cache가 덮은 몫은 `tokens_cache_read`에 따로 있고, 새로 계산한 것은 `tokens_in_uncached`다. 생성은 cache로 한 번만 계산한 token을 한 번만 센다.
- **예외로 끝난 연산.** 모델을 한 번이라도 부른 연산은 예외로 끝나도 행과 원시 출력의 줄을 남기고 그 예외를 그대로 올린다(모델을 부르기 전에 거부된 연산에는 행이 없다). `generate`의 출력 token과 원시 출력은 그때까지 나온 것이고, forward 수에는 끊긴 마지막 것도 든다(위쪽 어림). `loglik`은 실패한 후보의 행까지 남고 그 원시 출력의 `ll_sum`은 null이다. `activations`의 행은 정상 때와 같다. 상한을 넘긴 연산도 행과 원시 출력의 줄이 남고, 상한 초과는 그 연산의 예외와 원시 출력 쓰기의 실패보다 앞선다(도구 호출도 같다). 원시 출력의 줄만 쓰지 못한 연산은 INTERNAL이다.
- 구간은 투입(`feed`), 과제(`task`), Sleep(`sleep`. 투입에 귀속), 준비(`prep`. 바깥 loop와 적응 arm의 학습. 따로 보고)다. 보고의 `feed` 값은 Sleep을 이미 포함하므로 `sleep`과 더하지 않는다.
- 쓰기 step과 store 이동의 합계는 `write` 행과 `store` 행에서만 세고, store 층별 bytes는 `state` 행에 적는다. 같은 뜻의 `ext` 칸은 합계에 들지 않으므로 겹쳐 적지 않는다. 학습 군의 나머지 값(loop 수, depth, 적재 지연, 판정의 경우)은 nullable 확장 칸 `ext`에 자리가 있지만 `Meter`에 받는 인자가 아직 없다.
- **칸별 값**(`tier_values`): 증분은 그 칸의 투입과 과제이고, 누적은 작은 칸부터 그 칸까지의 투입(그 가운데 Sleep)이다. 과제와 준비에는 누적이 없다. 합이 아닌 값(최댓값, 분위수)은 그 범위의 행에서 다시 센다.
- **완전성.** 값을 내는 함수와 예산 판정은 끝난 run의 장부만 받는다(`complete=True`가 기본값). 아니면 LEDGER_MISMATCH다. 보는 것: 빈 장부, run이 둘, `call_index`의 빈자리와 겹침, `segment` 행이 없거나 둘인 구간, 칸의 후퇴, 투입 없이 과제가 있는 칸, 과제 없이 투입만 있는 칸, 투입 구간의 `state` 행 수와 순번, `clock_id`마다 `segment_seq`가 1부터 차례로 이어지지 않는 것(호출이 없는 구간은 `segment` 행 말고 흔적이 없어 번호로만 안다). 끝난 run의 장부를 청하면서 열린 구간도 받으라고 하면(`complete`와 `open_segments`를 함께) BAD_REQUEST다.
- **완전성이 보지 못하는 것.** 그 밖의 행 손실이다: 투입 구간 밖의 `state` 행, 마지막 `call` 행, `store`·`write` 행, 어느 시계의 끝에서 통째로 빠진 구간(뒤쪽 칸 전체가 그렇다. 가운데 구간이 빠진 것은 번호로 잡는다). 끝난 뒤에 잃은 행은 run이 끝날 때 적은 hash(`ledger.tsv`의 `metrics_sha256`, run 폴더의 `DONE`에 적힌 파일 hash)와 합계 대조(`check_report`)로 잡는다. 쓰는 도중에 잃은 행은 runtime이 세션을 닫을 때 파일을 다시 읽어 센 값(`budget_values`)을 자기가 세어 온 사용량과 견주어 잡는다(어긋나면 `DONE`이 INVALID다. 닫을 때의 자기 점검은 여섯을 본다: 끝난 run의 장부인가, 과제 구간이 있는 칸이 설정의 칸 목록과 같은가, 파일에서 센 예산 항목이 세어 온 값과 같은가, 합계가 파일의 행과 맞는가, `metrics.jsonl`의 행이 세션이 적은 행과 차례까지 같은가, `outputs/calls.jsonl`의 줄이 call 행과 하나씩 차례대로 짝이 맞는가(`call_index`, `call_kind`, 문항이나 조각의 id). 예산을 넘긴 것만으로는 INVALID가 아니다: 그 판정은 채점이 장부에서 한다).
- **`ledger.tsv`.** run마다 한 줄이고 합계 열은 run 전체의 값이다. 각 줄이 앞 줄의 sha256을 갖는 사슬이고, 끝 줄의 삭제와 변경은 `ledger_head`를 밖에 적어 두어야 잡힌다(끝 줄에는 그것의 hash를 가진 다음 줄이 없다). `tiers`는 과제 구간이 있는 칸, `task_score`는 `<칸>:<종류>=correct/scored/n`을 쉼표로 잇고 칸 사이를 `;`로 이은 것이다. 칸별 비용은 줄에 없고 `metrics_sha256`이 가리키는 파일에서 다시 센다. 같은 `run_id`는 한 번만 붙으므로 줄은 채점 뒤에 붙인다. FAILED와 INVALID인 run도 줄을 남기고(실패한 run이 사라지면 성공한 run만 보인다), INVALID에는 점수를 적지 않는다. 줄은 그 run 자신의 것이어야 한다: runtime의 `append_run_line`은 run 폴더의 이름, `DONE`과 manifest의 `run_id`가 같고 `manifest.json`의 sha256이 `events.jsonl` 첫 줄(`start`)에 적힌 봉인한 값과 같을 때만 줄을 만든다(다르면 LEDGER_MISMATCH이고 `ledger.tsv`는 그대로다). 그래서 봉인한 manifest를 잃었거나 봉인을 확인할 수 없는 run은 INVALID 줄도 없다: 부른 쪽이 받는 오류와 그 run의 `DONE`이 그것을 말한다. 장부가 깨진 FAILED·INVALID 줄은 계산 열과 점수를 비운다.
- **줄 하나의 검사**(`check_ledger_row`). 붙일 때와 읽을 때 모두 보고, `build_ledger_row`가 만들 수 없는 줄을 받지 않는다. 거부하는 것: OK인 줄에서 비면 안 되는 열(칸, `metrics_sha256`, 점수, 답 생성 요청 수, 투입과 과제의 호출·token·wall 열)이 빈 것, 점수의 칸이 `tiers`와 다른 것, 한 칸에 같은 종류가 둘인 것, `correct <= scored <= n`이 아닌 것, INVALID인 줄이나 칸이 없는 줄에 점수가 있는 것. 거부할 줄은 파일에 손대기 전에 거부한다. 점수가 적힌 줄에는 채점 결과 파일의 hash(`result_sha256`)가 있어야 한다.
- **물은 문항과 채점한 문항의 대조.** 채점기는 장부를 보지 않으므로 예측과 물어야 할 문항에서 함께 빠진 문항을 모른다. 그래서 OK인 줄을 만들 때(`build_ledger_row`) 과제 구간에서 물은 문항(`asked_items`. probe가 아닌 `call` 행의 문항 id)과 채점 결과의 문항을 칸마다 대조한다. 물은 문항은 모두 그 칸의 결과에 있어야 한다. 결과의 문항은 옮긴 것(`carried`. C4)과 unavailable을 빼고 모두 물은 문항이어야 한다. 옮겼다고 밝힌 문항은 그 칸에서 묻지 않았고 그 칸의 결과에 있어야 한다. 과제 구간의 probe가 아닌 호출이 문항 id를 적지 않았으면 물은 문항을 다 알 수 없으므로 OK인 줄을 만들지 않는다. 재질문은 물은 문항의 집합을 바꾸지 않는다. FAILED와 INVALID인 줄에서는 이 대조를 하지 않는다. 옮겼다고 밝힌 문항은, 그 칸의 결과에서 unavailable인 것을 빼고, 같은 run의 더 작은 칸에서 물은 문항이어야 한다.
- **예산**은 run 전체에 건다. 칸마다의 상한은 없다. 준비 구간도 든다.

| 항목 | 거는 값 |
|---|---|
| `calls` | 「모델 연산 전체 수」(모든 구간) |
| `tokens_in`, `tokens_out` | 같은 행의 논리 입력 token, 출력 token의 합 |
| `state_bytes` | `state` 행에 적힌 크기의 최댓값(끝값이 아니다) |
| `tool_calls` | 도구 호출 수(거부된 것도 센다) |
| `wall_ms` | `segment` 행의 wall의 합 |

- 예산 판정의 말은 넷이다: 「상한 없음」(`NO_LIMIT`), 「통과」(`WITHIN`), 「초과」(`EXCEEDED`), 「판정 전」(`PENDING`). 끝나지 않은 run(`complete=False`)의 판정은 「초과」나 「판정 전」뿐이다. 모든 항목에서 정확한 합과 상한의 정확한 값을 견주고 double로 옮기지 않는다(2^53을 넘는 정수 상한과 소수의 합에서도 맞다). 상한과 같으면 통과다. 돌려주는 사용량(`budget_values`, 판정의 `values`)은 표시용이고 판정은 `status`와 `exceeded`에 있다. 파일에 쓸 수 없는 실수 상한(`1e23` 등)은 받지 않는다. 상한에서 멈추기(BUDGET_EXCEEDED)와 파일 쓰기는 runtime의 일이다. runtime은 요청을 받을 때와, 묶음의 둘째 문항부터 군에 묻기 앞마다(하나씩 보낸 것과 같은 자리에서 멈춘다. 그렇게 멈춘 묶음의 응답에는 앞 문항의 답이 실리지 않고, 그 답은 예측으로만 남는다) 「그 자리에서 닫으면 장부에 남을 값」과 상한을 견준다: 열린 과제 구간의 시간은 마지막 답까지, 투입과 준비 구간의 시간은 지금까지다. 구간이 닫힌 사이에 쉰 시간은 들지 않는다. 같은 과제 구간에서 쉰 뒤의 질문은 받아들여지고, 그 연산 뒤에 장부가 쉰 시간까지 실어 초과를 말한다. 과제 구간의 마지막 답 뒤에 든 저장의 시간은 상한에 들지 않는다(이 시간 규칙은 감독의 읽기다. §5의 「구간의 끝」 줄). 군의 `feed_piece`, `end_feed`, `retract_source`, `replace_source`가 상한에 끊기면 state가 원천 장부와 맞는지 알 수 없으므로, 그 run은 중단하지 않고 `DONE`이 INVALID다(군이 결과를 돌려준 뒤에 적은 state 크기가 상한을 넘긴 것은 들지 않는다).
- 계정에서 나온 값은 추적 파일에 넣지 않는다.
- 보고서는 「답 생성 요청 수」와 「모델 연산 전체 수」를 나란히 낸다. Transformer 방식의 「LLM 호출 수」와 같은 줄에 놓는 값은 「모델 연산 전체 수」다. OPEN: 사용자 확인 전이다(USER 2026-12-02가 정한 다섯 값 가운데 하나의 정의다).
- 시점: schema는 계약 task 뒤. 모델 역할은 P1-T01·T03 전에 필요하다.

### C4 채점을 부르는 방법

- 정해진 곳: docs/18 §3.5, data-spec §8. 코드: [scoring.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/scoring.py), [matching.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/matching.py), [prompt.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/prompt.py), [askback.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/askback.py). `fcl-eval score` 명령의 본체는 아직 없다(인자, 레코드, 채점 함수 `score_run`까지 있다).
- 채점은 runtime과 다른 프로세스다: `fcl-eval score --run-dir … --oracle-dir … --mode …`. runtime은 정답 폴더의 경로를 받지 않는다. `--oracle-dir`은 세계 폴더의 `oracle/`을 가리키고, 채점기는 그 상위 폴더를 세계 폴더로 읽는다(문항, 이름, 칸마다의 문항, 세계 hash). 폴더의 이름이 `oracle`이 아니거나 상위가 세계 폴더가 아니면 인자 오류다(명령의 본체와 함께 만든다). 모델 역할 전용 채점은 같은 정답 폴더를 읽는 확장 명령으로 둔다.
- **입력**은 run 폴더의 `outputs/predictions.jsonl`이다. (문항, 칸)마다 한 줄이고(그 칸에서 그 문항을 처음 물은 요청의 답이다. 같은 문항을 같은 칸에서 다시 물은 요청의 답은 `outputs/reasks.jsonl`에 남고 채점에 쓰지 않는다. 형식 실패 뒤의 재질문의 줄이 아니다), 형식 실패로 재질문했으면 그 답을 채점한다. 예측 레코드는 `logprobs_by_option`과 `ask_back_struct`의 key가 꼭 있어야 한다(null 가능). ask 응답에서는 두 key를 뺄 수 있으므로 옮길 때 null로 채운다.
- **결과 레코드**(`result.json`)에는 `run_id`, `world_hash`, 읽기 방식, 렌더링, `status`와 `grade`(판정하는 쪽이 준다), `ledger_match`, `invalid_reasons`, 문항마다의 결과 `items`, 칸마다의 `tiers`가 있다. `tiers/<칸>`은 `by_type`, `askback`, `secondary`(종류를 합친 값은 여기에만), `required`(물어야 할 문항 수), `missing`(빠진 문항 id)이다. 칸끼리는 합치지 않는다. `askback`에는 답 가능 문항에서 값 하나를 답하면서 보류 문구를 붙인 답의 수와 비율(`hedged_answers`, `hedged_answer_rate`. 분모는 채점한 답 가능 문항 수)이 있다. 정답률은 그대로 두고 여기에서만 드러낸다(§5의 C4 줄).
- `by_type/<종류>`의 `n`은 받은 예측 수, `scored`는 정답률의 분모(`n`에서 unavailable과 INVALID를 뺀 수. 형식 실패와 답 가능 문항의 보류는 분모에 남는다), `correct`는 정답 수다(되묻기 문항은 옳은 보류의 수).
- **채점의 판정용 경로는 `score_run`이다.** 그 세계의 문항 레코드 전부, 예측, 그 세계의 사람 이름, run이 돈 칸의 이름을 받는다. 칸마다 물어야 할 문항은 `files.cell_item_ids`로 스스로 구하고, 예측마다 그 칸의 정답으로 가른 뒤 집계한다. 매칭 결과를 밖에서 받지 않으므로 다른 칸의 정답으로 얻은 판정이 섞일 수 없다. `aggregate`는 매칭 결과를 믿는 낮은 층의 함수이고 판정에 직접 쓰지 않는다.
- 예측이 빠진 문항이 하나라도 있으면 run이 INVALID이고 사유는 `MISSING_ITEMS`다. 답하지 못한 문항도 `unavailable`로 줄을 남긴다. `score_run`이 오류로 치는 것: 그 칸에서 묻지 않는 문항의 예측, run이 돌지 않은 칸의 예측, 같은 (문항, 칸)의 예측 둘, 물을 문항이 없는 칸, id가 같은 문항 레코드 둘, 값 영역이 사람 이름인 문항의 선택지가 받은 사람 이름에 없는 것(다른 세계의 이름). `status`가 PASS인데 빠진 문항이나 다른 INVALID 사유가 있어도 오류다: 판정하는 쪽은 채점 전에 PASS를 줄 수 없다.
- **판정의 값.** 결과 상태(PASS, FAIL, INCONCLUSIVE, BLOCKED, NOT RUN)는 미리 정한 조건에 대한 판정이고 등급은 주장 단위로 준다([08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §8, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3). `fcl-eval score`는 그런 조건을 갖고 있지 않으므로 판정하지 않는다: 모든 결과에 NOT RUN과 등급 0을 적고 인자로 바꿀 수 없다. run을 근거로 쓸 수 있는지는 결과 상태가 아니라 따로 드러낸다(INVALID 사유, `ledger_match`, 가중치의 출처, 코드 상태). 사전에 등록한 기준으로 판정하는 실험처럼 조건을 가진 쪽은 `RunState`에 그 값을 준다. 주장 단위의 판정을 보고서에 싣는 방법은 P0-2의 보고 단계에서 정한다(§5).
- **문항 결과의 자기 일관성.** 결과 레코드의 문항마다 범주, 하위 구분, 값의 수, 표지가 매칭 규칙의 갈래 하나와 맞아야 한다(갈래의 표는 `scoring.py`에 있다). 맞지 않는 결과 레코드는 `check_result`가 거부하고, 결과를 쓰고 읽는 함수와 장부 줄을 만드는 함수가 모두 그것을 부른다.
- **앞 칸의 예측 옮기기.** `base`와 `oracle-ctx`는 앞 칸에서 물은 문항을 뒤 칸에서 다시 묻지 않는다(docs/18 §8.1). 그 문항의 요청(prompt와 생성 설정)이 앞 칸과 byte 단위로 같을 때만 앞 칸의 예측을 뒤 칸의 예측으로 옮기고, 다르면 그 칸에서 다시 묻고 호출로 센다. 채점은 뒤 칸의 예측이 있어야 하고(없으면 빠진 문항이다) 옮긴 예측을 뒤 칸의 정답으로 가른다.
- 옮긴 예측을 두는 자리: runtime이 쓰는 `outputs/predictions.jsonl`에는 넣지 않는다. 그 파일은 runtime이 실제로 받은 답만 담고, run이 끝날 때 hash가 굳는다. 실행기가 run이 끝난 뒤 run 폴더에 옮긴 기록(문항, 칸, 가져온 칸)을 따로 남긴다. 채점기는 옮긴 줄마다 두 칸의 요청을 세계 파일에서 다시 만들어 byte 단위로 같은지 확인한 뒤 앞 칸의 예측을 뒤 칸의 예측으로 놓고 채점하고, 결과에 그 기록의 sha256을 싣는다(결과 레코드의 선택 key `carried_sha256`. 옮긴 문항이 없으면 key가 없다). 어긋나면 그 run은 INVALID다. 한 칸의 문항이 모두 옮길 수 있는 것이면 옮기지 않고 그 칸에서 모두 다시 묻는다(과제 구간에는 질문이 하나 이상 있어야 하고, 장부는 결과의 칸이 과제 구간이 있는 칸과 같기를 요구한다). 장부 줄을 만들 때는 옮긴 문항을 `carried`로 밝힌다(C3). 옮긴 문항이 있는데 결과에 `carried_sha256`이 없거나 그 반대면 장부 줄을 만들지 않는다(`LEDGER_MISMATCH`). 「가져온 칸」은 runtime이 그 문항을 실제로 물은 칸이다(옮겨서 생긴 중간 칸이 아니다). 결과의 그 key(`RunState.carried_sha256`)와 장부의 그 대조는 코드에 있다. 옮기는 코드와 그 기록의 파일은 채점 명령을 만드는 작업에서 만든다.
- 선택 모드에서는 선택지 안의 값만 답으로 센다. 단, 되묻기 문항의 보류에 붙은 추측은 선택지 밖의 값도 센다. 그래서 가까운 개체의 이름 없이 값을 붙인 보류는 생성 모드와 같이 confab(`confab_hedged`)이다.
- `ledger_match`는 null일 수 있다(장부 대조 전). false면 run이 INVALID다(`LEDGER_MISMATCH`). 판정용 채점기는 통과에 true를 요구한다(다음 작업에서 만든다).
- 종료 코드는 0(채점함), 1(채점기 오류), 2(인자나 입력 형식), 3(INVALID. `result.json`은 쓴다)이다. 예측 파일이 읽히지 않거나 줄이 형식에 맞지 않아도, run과 세계와 칸을 확정할 수 있으면 그 사유를 INVALID 사유로 적고 읽지 못한 예측을 빠진 문항으로 두어 결과를 쓴다(3). 결과 레코드 자체를 만들 수 없는 입력(run manifest가 읽히지 않음, 세계 폴더가 아님, 인자의 읽기 방식이 봉인된 값과 다름)은 아무 파일도 쓰지 않고 2다(명령의 본체와 함께 만든다).
- 모든 군과 arm은 `prompt.render_prompt`와 `prompt.render_retry`로 묻고, 다시 물을지는 `matching.needs_retry`가 정답 없이 정한다. 답 줄은 마지막 「Answer:」 뒤의 첫 줄이고 빈 줄을 건너뛰지 않는다. `needs_retry`는 채점의 형식 실패 판정과 다를 수 있다.
- **`choice-pmi`의 문맥.** 조건부 loglik의 문맥은 선택지를 보이지 않는 생성 틀(`render_prompt(context, question)`)이고 사전 loglik의 문맥은 `prompt.ANSWER_CUE`뿐이다(data-spec §8.1의 식). 선택지 다섯마다 두 값을 따로 계량하고 재질문은 없다(생성이 없다). 답할 수 없음(unavailable)을 정하는 여유는 세 방식 모두 최대 출력 token이다: `choice-pmi`도 같은 여유를 쓰므로 `gen`과 불가 문항이 같다. 후보의 token 수를 미리 재는 자리는 backend 계약에 두지 않는다. 정해졌고 코드에 아직 없다(Transformer 군의 어댑터와 함께 만든다).
- 되묻기 응답 틀의 문구는 `fcl/contracts/`의 상수로 두고(`askback.render_askback`. 종류는 clean, askback, estimate), 계약 테스트 하나가 「그 틀로 만든 응답이 보류의 세 범주로 채점된다」를 본다.
- 형식 실패 뒤의 재질문 1회는 학습 군에도 같게 적용하고, 그동안 state를 바꾸지 않으며 장부에 표시한다.
- 시점: 매칭 규칙은 계약 task 뒤, 끝까지 도는 채점은 뼈대 task 뒤. 모델 역할은 P1-T02 전에 필요하다.

### C5 군 어댑터 인터페이스

- 정해진 곳: docs/18 §10.1, docs/21 §8.2. 코드: [adapter.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/adapter.py).
- 메서드(`GroupAdapter`): 능력 표시(`capabilities`), arm의 설정(`arm_manifest`), state digest(`state_digest`)와 아래 표의 것. 능력이 없는 군도 `fork_probe`, `diff`, `sleep`을 정의하고 `super()`의 것을 부른다(UNSUPPORTED_OP). `store`는 store가 있는 군만 정의한다.

| op | 어댑터 메서드 |
|---|---|
| `session_start` | `open_session` |
| `experience_add` | `feed_piece`(조각마다 한 번, 순서대로) |
| `end_feed` | `end_feed` |
| `ask`, `task_batch` | `ask`(묶음을 받는 메서드는 없다) |
| `fork_probe`, `diff`, `sleep`, `store` | 같은 이름 |
| `save`, `restore` | 같은 이름(원자적 commit과 manifest는 runtime) |
| `source_retract`, `source_replace` | `retract_source`, `replace_source` |
| `models_check`, `status`, `shutdown` | 없음(runtime이 처리한다) |

- state를 바꾸는 메서드는 `StateChange`(크기와 기록)를 돌려주고 runtime이 크기를 적는다. 새로 넣은 것이 없는 `end_feed`는 state를 바꾸지 않는다. runtime이 이것을 본다: 앞선 `end_feed` 뒤에 넣거나 철회·교체한 것 없이 받은 `end_feed`(새 조각 없는 다음 칸, 투입을 끝낸 저장본을 복원한 뒤)가 state digest를 바꾸면 구간과 크기의 행을 남긴 뒤 INTERNAL로 세션을 끝낸다(`DONE`은 INVALID다. 크기 상한을 함께 넘겨도 응답은 INTERNAL이다). 철회·교체 뒤의 digest는 빈 state에 남은 조각을 차례로 넣은 것과 같다(생성물이 있는 arm의 비결정성은 따로 표시한다).
- **arm manifest.** 군은 arm의 설정을 JSON으로 쓸 수 있는 값으로 내놓는다(`arm_manifest`. `open_session` 뒤에 부른다. 예: prompt 틀의 hash, 최대 출력 token, 멈춤 규칙, 재질문 상한). runtime은 그것을 정규 JSON으로 쓴 bytes의 sha256(`hash_obj`. 수가 십진 문자열이 되는 hash용 규칙이고 파일용 `json_bytes`가 아니다)을 `session_start` 응답과 run manifest의 `arm_manifest_sha256`에 싣는다. hash를 내는 함수는 계약에 하나만 두고 runtime, 채점, 시험이 같이 쓴다. 채점 쪽이 설정을 다시 만들 수 있는 군(지금은 transformer)은 그 함수로 다시 계산해 run의 값과 견준다. `arm_manifest`는 계약의 메서드다(정의하지 않은 군은 만들 수 없다). 답에 영향을 주는 설정 전부를 주고 시각·경로·순번은 넣지 않는다. hash를 내는 함수는 `adapter.arm_manifest_sha256`이다. 수를 십진 문자열로 바꿔 hash하므로 수 40과 글 "40"을 구별해야 하는 설정이 있는 군은 값에 형을 드러낸다. 돌려준 것에 최대 출력 token(`max_new_tokens`)이 없으면 runtime은 세션을 열지 않는다.
- backend(`Backend`): `spec`, `abilities`, `model_record`, `model_max_context`, `weights_origin`, `weights_sha256`, `stop_token_ids`, `count_tokens`, `encode`, `generate`, `loglik`, `activations`, `autograd`, `attach_delta`, `replace_delta`, `detach_delta`, `kv_cache_tokens`, `drop_kv_cache`. 계량기를 받아야 열리고(`OpenBackend`) 모델 호출을 스스로 적는다. 모듈을 직접 쓰는 자리는 `autograd` 하나다. 임베딩 메서드는 아직 없다. backend는 모델의 최대 context 길이(`model_max_context`. served W는 이것보다 크지 않다)와 가중치의 출처(`weights_origin`. 고정한 revision의 가중치인지 무작위 초기화인지. 값은 `vocab.WEIGHTS_ORIGINS`)를 밝힌다. 무작위 초기화로 돈 run은 manifest에 그렇게 남는다. 그런 run은 경로만 확인하는 리허설이고 판정용 결과가 아니다. `encode(text, *, template)`은 모델을 부르지 않고 token id를 준다(`template`이 참이면 `generate`와 `loglik` 문맥의 틀을 씌운 것, 거짓이면 `loglik` 후보의 맨 token). `weights_sha256()`은 메모리에 있는 기반 가중치의 hash이고 얹은 변화량은 들지 않는다(runtime이 세션의 처음과 끝에서 견준다). `stop_token_ids`는 생성이 실제로 멈추는 종료 token의 id이고 겹침 없이 오름차순이며 run manifest의 `execution.decode.stop_token_ids`에 실린다. backend는 계량을 지나지 않는 모델 호출을 막는다: 부분 모듈(층, mlp, lm_head, embedding 등)의 직접 호출은 `autograd` 블록 안이든 밖이든 BAD_REQUEST이고, 모델 통째의 forward는 블록 안에서만 되고 세어진다. `generate`, `loglik`, `activations`가 도는 동안 군의 hook이 모델 통째를 다시 부른 것도 돌기 앞에 BAD_REQUEST다(hook이 그 예외를 잡으면 바깥 연산은 그대로 끝난다). 블록 안의 forward에서 다시 부른 것은 그 블록의 forward 하나로 세고, hook 안에서 부른 backend의 연산은 제 행을 갖는다. 이 막이는 실수를 잡는 것이다: 가중치를 꺼내 torch 함수로 따로 계산하거나 `forward`를 클래스에서 꺼내 부르는 군은 잡지 못하고, hook 안에서 부른 클래스의 `forward`나 모델의 부분(`model.model`, 층)은 거부하지도 세지도 않는다(군의 코드 검토가 본다). 군은 `model.forward`를 감싸지 않는다(감싸면 `generate`와 `loglik`이 거부된다). gradient checkpointing은 backward가 층을 다시 부르므로 거부되고, batch 차원이 없는 forward도 거부된다. `autograd` 블록은 그것을 연 군의 호출 안에서 닫는다. 군의 `feed_piece`, `end_feed`, `retract_source`, `replace_source`, `ask`가 블록을 연 채 끝나면(돌아왔든 예외로 나왔든) runtime이 닫는다: 그때까지의 forward와 backward는 call 행 하나와 원시 출력의 줄 하나로 그 구간에 남고, backend가 건 hook은 남지 않으며 gradient 설정은 호출 앞의 것으로 돌아간다. 그 요청은 군의 다른 오류나 상한 초과가 겹쳐도 INTERNAL이고, 세션이 끝나며, 중단하지 않고 `DONE`이 INVALID다. `ask`에서 그랬으면 digest 없는 `asked` 이벤트만 남고 답은 버린다. 예외로 나가며 `with`가 스스로 닫은 블록이면 그 예외의 코드로 답한다. 그래서 세션에 주는 backend는 열린 블록을 닫는 `watch_blocks`도 갖는다(runtime 안의 약속이고 계약의 `Backend`에는 없다). 구현은 PyTorch backend 하나다(`fcl/runtime/backend/`). 돌린 것은 무작위 초기화 소형 모델(CPU)까지다.
- 계량기(`Meter`)의 메서드는 다섯이다: `call`, `write_step`, `store_move`, `tool_call`, `state`. 행과의 대응은 C3의 표다. 어느 문항이나 조각인지는 runtime이 문맥으로 정하므로 군이 적지 않는다. 군은 BUDGET_EXCEEDED를 잡지 않는다.
- **군이 모델과 계량기를 쓸 수 있는 때.** 계량되는 모델 연산(backend의 호출)과 군의 직접 계량(`tool_call`, `write_step`, `store_move`)은 runtime이 `feed_piece`, `end_feed`, `retract_source`, `replace_source`, `ask`를 부르는 동안이면서 구간이 열려 있을 때만 된다. 그 밖(`open_session`, `capabilities`, `arm_manifest`, `state_digest`, `save`, `restore`, `diff`, 이미 끝낸 투입을 이은 프로세스에서 다시 받는 `end_feed`)에서는 forward나 행을 만들기 전에 BAD_REQUEST다. 세션을 여는 중에 쓰면 군이 그 거부를 삼켜도 `session_start`가 INTERNAL이다. `save`, `restore`, `diff`와 구간 없이 받은 그 `end_feed`에서 군이 거부를 삼켜도 요청은 BAD_REQUEST로 끝난다: 저장본은 남지 않고, `restore`와 `end_feed`는 세션을 끝내며, `save`와 `diff`는 그 요청만 실패한다(뒤에 잰 state digest가 다르거나 재지 못한 것이 이것보다 앞선다). 그래서 복원하면서 모델로 다시 계산하는 군은 만들 수 없다: 결과를 저장본에 넣거나 복원 뒤의 첫 투입이나 첫 질문에서 계산한다. 저장할 때 모델을 쓰는 군은 종료할 때의 자동 저장이 거부되어 중단 설정의 run이 INVALID로 끝난다. `Meter.call`은 이 창 밖에서도 거부되지 않는다(군이 제 연산을 적는 자리다).
- state digest(`digest_state`)는 답에 영향을 주는 것 전부를 덮는다: 본문, 논리적 순서, 세션 경계의 패턴(어느 조각이 새 세션의 첫 조각인가), 자료형 표지(조각, 생성한 글, bytes, 일반 mapping을 구별한다). 시각, 관리용 순번, 세션의 이름은 넣지 않는다. 논리적 순서의 조각은 목록 하나에 담는다. 다른 값에 든 시각·경로·순번은 군이 뺀다.
- 시험대 역할이 요구하는 것: 모든 호출, 학습 step, store 이동은 주입받은 계량기를 거친다(계량기는 backward, 쓰기 step, store 이동을 받는다). 정답 폴더에 접근하지 않는다. 만든 내용에는 `origin="generated"`를 붙인다(`GeneratedText`로 감싼다). 계약 테스트를 실제 가중치로 통과한다.
- 모델 역할이 요구하는 것: backend는 autograd가 되는 PyTorch 모듈을 넘겨준다(추론 전용 경로로는 모델 역할의 군이 들어올 수 없다). 장치와 dtype은 세션을 여는 요청으로 고르고 run manifest에 남긴다(장치는 요청의 글자 그대로 `execution.device`에). 은닉 상태와 FFN 활성을 읽을 수 있어야 하고, 변화량이 바뀌면(얹기, 바꾸기, 떼기, `autograd`를 나갈 때) KV cache를 무효로 한다. 모델 역할이 쓰는 세계에서는 Transformer arm도 같은 backend와 같은 dtype으로 돈다.
- KV cache의 의무는 `check_delta_drops_kv_cache`로 점검한다. 이 함수는 얹기·바꾸기·떼기만 보고 cache를 `loglik`으로만 채운다. 실제 backend의 시험은 `generate`로 채워 `kv_cache_tokens`가 0보다 큰지 먼저 확인하고, `autograd`를 나간 뒤를 따로 본다.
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
| C2·C4 미룸 | 물은 질문의 본문이 그 세계의 것인지의 대조. Transformer 군은 채점이 입력 글을 세계 파일에서 다시 만들어 원시 출력의 hash와 견준다(채점 명령을 만드는 작업에서 넣는다). 넣은 조각은 모든 군에서 장부 `state` 행의 조각 id와 root ID로 견준다(root ID가 조각 id와 글의 hash다). 입력 글을 다시 만들 수 없는 군의 질문 본문은 runtime이 요청의 hash를 남기는 자리가 있어야 한다 | P1의 계약 보충 |
| C4 | 주장 단위의 판정(결과 상태와 등급)을 보고서에 싣는 방법. 지금 `fcl-eval score`는 판정하지 않고 NOT RUN과 등급 0만 적는다 | P0-2의 보고 단계 |
| C5 계약 요청 | 생성 결과(`Generation`)에 상위 k log-prob와 멈춤 규칙을 싣는 자리. 코드에 아직 없다 | 넣을지와 꼴을 정해야 한다 |
| runtime의 한계 | 고칠지 정할 것. `activations`가 도는 동안 군의 hook이 backend의 다른 연산이나 모델의 부분(`model.model`)을 부르면 돌려받는 값이 안쪽 호출의 것과 섞인다(backend의 연산은 제 행이 있어 계량은 맞다). 중단된 동안 상태 폴더에서 판의 폴더와 그 판을 가리키는 기록을 함께 잃으면 이어받은 세션이 그 번호를 다시 쓸 수 있다. 닫거나 중단할 때 읽기나 쓰기가 한 번 실패하면 `DONE`도 중단 이벤트도 없는 폴더가 남을 수 있다: 그 폴더는 장부 줄이 되지 않고 이어받을 수 없다. 끝 이벤트의 status는 `DONE`이 있을 때만 뜻이 있고, 끝 이벤트의 `metrics_sha256`은 빠질 수 있다(장부 줄의 값은 파일에서 다시 낸다) | 판정 경로의 독립 검토에서 정한다 |
| runtime의 한계 | 다음 작업에서 닫는 것. 상태 폴더를 훑거나 저장본의 기록을 읽다가 저장 장치가 한 번 실패하면 runtime은 그것을 「없음」으로 읽고 이어 간다. 그래서 셋이 생길 수 있다: 파일 hash가 빈 채로 게시되는 저장본(그 저장본의 `restore`는 LEDGER_MISMATCH다), 이름이 같은 다른 실행의 기록이 옮겨져 있는 폴더에서 다른 이름의 저장본의 판 폴더가 지워지는 재저장, 이름을 적지 않은 `restore`가 가장 나중 것이 아닌 앞의 저장본을 고르는 것(응답과 이벤트는 실제로 복원한 이름을 싣는다). 셋 다 state와 원천 장부와 기록은 서로 맞지만, 실패를 알리지 않은 채 그 run이 `DONE` OK로 끝날 수 있다. 새 판의 파일을 fsync할 때의 훑기와, 파일이 있는지를 묻는 두 자리(상태 폴더의 `lock`, run 폴더의 `DONE`)도 실패를 「없음」으로 읽는다 | 채점 명령을 만드는 작업의 첫 단위 |
| runtime의 한계 | 그대로 두는 것. 군이 상한 초과의 예외를 삼키면 같은 요청 안에서 모델을 더 부를 수 있다: 그 연산은 모두 행으로 남고 응답은 BUDGET_EXCEEDED지만 `DONE`은 OK일 수 있다(초과는 `DONE`의 status가 아니라 `check_budget`이 장부에서 판정한다). 실패하면서 상한도 넘은 질문에는 `ask-failed` 이벤트가 없다(`budget-exceeded` 이벤트가 예산을 말한다). 계량기보다 먼저 나는 backend의 거부(served W를 넘는 입력, 블록 밖에서 직접 부른 모델)와, 세션을 연 뒤 `state_digest` 안에서 난 거부를 군이 삼키면 요청은 성공한다(모델은 돌지 않는다). 조각을 넣은 뒤로 다음에 잴 때까지(조각과 조각 사이, 조각 다음에 온 다른 요청이나 `shutdown`의 앞) 요청 없이 바뀐 state는 견줄 값이 없어 잡지 못한다. 투입이나 과제를 열기 앞의 준비 구간에서 하는 복원은 군을 부르기 앞에 재지 않는다: 그 사이에 바뀐 state는 복원이 덮는다. `manifest.json`과 `events.jsonl`을 함께 이름이 같은 다른 실행의 것으로 바꾼 run은 INVALID 줄로 남고 그 줄은 바뀐 파일의 신원을 싣는다. 중단 이벤트의 값을 서로 맞춰 바꾼 것(다른 저장본의 이름과 그 hash), 이을 때 쓰지 않는 값(시각, host 상태)을 바꾼 것, 값이 같고 글만 다른 줄(줄바꿈 앞의 빈칸이나 CR)과 `DONE`의 목록까지 손으로 맞춘 폴더는 가려내지 못한다. 이어받은 세션이 첫 복원에서 모아 둔 이벤트를 쓰지 못하면 run은 중단된 그대로가 아니라 INVALID로 끝난다. 예외로 끝난 연산의 원시 출력까지 쓰지 못하면 응답의 코드는 첫 예외의 것이 아니라 INTERNAL이다. 물은 문항이 하나도 없는 칸은 계약의 장부 검사(`check_metrics`, `check_report`)가 받는다: 그런 run을 거르는 것은 `DONE`의 status다. 기록 파일이 link이면 쓰기가 link를 따라간다(run 폴더 안의 link는 `DONE`이 INVALID다). 이벤트를 쓰지 못한 저장의 저장본은 되돌리지 않는다. 군이 여는 중에 run 폴더에 둔 `totals.json`은 run을 닫을 때 덮어쓴다(남는 기록은 그 run의 것이다). 저장하다 끝난 프로세스의 임시 폴더와 끝나지 않은 저장의 판은 치우지 않는다. git 저장소가 아닌 곳에서 코드 상태를 읽으면 추적 밖 파일의 내용이 바뀌어도 그 hash가 그대로다(이름 목록만 센다). 질문, 저장, `diff`마다 두 번 재는 state digest(질문의 것은 과제 구간의 wall에 든다), 세션마다 두 번 재는 가중치 hash, 모든 부분 모듈을 감싼 막이의 시간 비용은 재지 않았다 | 시간 비용은 첫 GPU 실행에서 잰다. 나머지는 정하지 않음 |
| C5 | 군이 모델과 계량기를 쓸 수 있는 때를 다섯 호출로 좁힌 것(감독이 정했다). 복원하면서 모델로 다시 계산하는 군과 저장할 때 모델을 쓰는 군은 만들 수 없다 | 모델 역할의 군을 설계할 때 다시 본다 |
| C3 | 구간의 끝에 대한 읽기(감독의 읽기): 투입 구간은 `end_feed`의 처리가 끝날 때 닫히고 요청 사이의 대기를 포함한다. 과제 구간은 끝을 알리는 요청이 없으므로 마지막 답의 때로 닫힌다. 요청을 받을 때의 시간 대조도 이 읽기를 따른다(C3의 예산) | 사용자 확인 |
| C3 | docs/18 KS-10의 압박 기준의 단위(감독의 읽기): 지금 runtime은 PSI `some avg10`의 퍼센트 수를 0.1과 견준다(0.1%를 넘으면 오염으로 적는다). 문서의 0.1을 비율로 읽으면 10%다. 엄격한 쪽으로 두었고 원래 값이 이벤트에 남는다 | 첫 클라우드 자료를 본 뒤 |
| C2 | 복원이 저장 뒤의 철회와 교체도 되돌린다는 읽기(감독의 읽기. C2의 「저장과 복원」) | 사용자 확인 |
| C2·C3 미룸 | 세션 예산(`protocol.BUDGET_SCHEMA`의 여섯 항목)과 run manifest의 예산 schema를 하나로 맞추는 것 | 정하지 않음 |
| C2 미룸 | arm 이름 목록 둘(계약의 등록표 `registry.ARMS`와 run manifest)을 하나로 잇는 것 | 정하지 않음 |
| 계약 검사 | 계약 코드가 아직 보지 않는 것(독립 검토에서 나온 빈 곳은 닫았고 본문에 적었다). `score_run`에 준 문항들이 한 세계의 것인지와 `world_hash`가 그 세계의 것인지(채점 명령이 세계 폴더에서 읽어 맞춘다). 읽기 방식에 따른 갈래의 제한(`choice-pmi`에서는 값이 둘일 수 없다). 임베딩이나 도구 호출만 있고 답을 내는 호출이 없는 문항도 물은 문항으로 세는 것(검색을 쓰는 방식을 들일 때 정한다). 옮긴 예측의 글이 앞 칸의 것과 같은지(채점 명령이 본다). 점수에 과제 종류 다섯이 모두 있는지. 보고의 열 합(`report_totals`)은 double로 더하므로 2^53을 넘는 합에서 차이를 놓칠 수 있다. 어느 시계의 끝 구간이 통째로 빠진 것(실행기가 닫을 때 따로 대조한다) | 채점 명령과 실행기를 만드는 작업, 검색을 쓰는 방식은 P0-2 |
| C4 | 답 가능 문항에서 보류 문구와 값을 함께 쓴 답을 정답으로 세는 규칙(docs/18 §3.5의 순서: 값을 먼저 찾고 값이 없을 때만 보류를 본다). 늘 보류 문구를 붙이는 응답자가 답 가능 문항과 되묻기 문항 양쪽에서 점수를 얻는다. 그런 답의 수와 비율은 결과에 따로 싣는다(`hedged_answers`, `hedged_answer_rate`) | 규칙을 바꿀지는 사용자 확인 |
| 역할 | 판정용 실행을 시험대 역할이 돌린다는 읽기 | 사용자 확인 |

## 6. 변경 기록

| 날짜 | 내용 |
|---|---|
| 2026-12-23 | 처음 씀. 두 계획 작성 쪽의 초안(2026-12-08)과 서로의 검토를 합침. 코드 위치 D-23 (a)는 USER 2026-12-23 승인 |
| 2026-12-23 | 계약 코드(`fcl/contracts/`)와 계약 시험(`tests/contract/`)이 생겼다. 그에 맞춰 공통 절을 더하고 C1~C5에 코드로 정해진 것을 적었다. run과 칸의 관계, 장부의 행 다섯 종류, 완전성과 예산의 판정을 정했다. §5에 계약 요청과 미룬 것, 계약 검사의 알려진 빈 곳을 더했다 |
| 2026-12-23 | 계약 수리. 독립 검토에서 나온 빈 곳을 코드에서 닫고 본문을 맞췄다: 쓰기와 읽기가 같은 수를 받는 것, 이름의 검사, 후보 점수의 값 규칙, 응답 대조(저장본, 모델과 revision), 호출 행의 규칙, 구간 번호의 연속, 장부 줄 하나의 검사, 물은 문항과 채점한 문항의 대조, 정확한 예산 비교, 판정용 채점 경로(`score_run`)와 문항 결과의 자기 일관성, 보류 문구를 붙인 답의 수와 비율. 옮긴 예측을 두는 자리를 정했다(C4). 다음 작업에서 코드에 넣을 계약 추가 넷을 먼저 적었다(C2 둘, C3, C5. §5) |
| 2026-12-23 | 채점 명령을 만들기 전에 정한 것을 적었다: `--oracle-dir`의 뜻, 채점 명령은 판정하지 않는다는 것(NOT RUN과 등급 0), 옮긴 기록의 hash를 결과가 싣는 key와 장부의 대조(C4), 군이 arm의 설정을 내놓는 메서드와 그 hash(C5). 뒤의 둘은 코드에 아직 없다(§5) |
| 2026-12-23 | 채점 명령의 명세를 독립 검토한 뒤 정한 것을 적었다: run의 읽기 방식을 manifest에 봉인하는 것(C3), sealed 세계를 확인한 봉인과 견주는 함수(C1), arm 설정의 hash는 hash용 정규 JSON으로 낸다는 것(C5), `choice-pmi`의 두 문맥과 여유(C4), 읽히지 않는 예측의 처리와 종료 코드(C4), 장부 끝 줄의 변경도 밖의 끝 hash가 있어야 잡힌다는 것(C3). 앞의 넷은 코드에 아직 없다 |
| 2026-12-24 | 판정 경로의 앞부분(runtime, PyTorch backend, 원격 실행 도구, 생성기의 재료)이 생기고 runtime이 독립 검토와 수리를 거쳐 본문을 맞췄다. §5의 계약 요청 여덟(C1, C2 둘, C3 둘, C4, C5 둘)이 코드에 들어가 뺐다. C2에 runtime이 받는 op와 능력 목록, 「저장과 복원」(복원의 대조, 예외로 끝난 복원, 끝나지 않은 저장, 판의 번호와 방금 게시한 판), 「상태 폴더의 잠금」(실패한 시작, 봉인하기 앞에 있던 기록 파일), 「중단과 이어받기」(중단 이벤트의 값과 줄의 끝), 「runtime이 막으려는 것의 범위」, 「닫을 때 다시 보는 것」(기록 파일의 내용, 투입이 끝났는가), 「state digest를 견주는 자리」, 답하지 못한 질문의 `ask-failed`를 더했다. C3에 칸의 경계, 입력 하나의 것이 아닌 state 크기의 행, 물은 차례(`ask_index`)와 답 생성 요청 수와 과제 구간의 입력 수, backward가 섞인 행의 FLOPs 어림과 KV cache의 셈, 예외로 끝난 연산, 닫을 때의 자기 점검, 장부 줄의 신원, 시간의 규칙과 상한에 끊긴 state 변경, 읽기 방식의 봉인을 적었다. C5에 arm 설정의 hash, backend의 새 자리 셋과 막이의 범위, 닫지 않은 `autograd` 블록, 군이 모델과 계량기를 쓸 수 있는 때와 삼킨 거부를 적었다. §5에 runtime의 한계(고칠지 정할 것, 다음 작업에서 닫는 것, 그대로 두는 것)와 감독의 읽기 셋(구간의 끝, KS-10의 단위, 복원과 철회)을 더했다 |

# 22. P0(시험대) ↔ P1(모델) 계약

> 상태: **PROPOSAL** (2026-12-23). 계약 코드(`fcl/contracts/`)와 계약 시험(`tests/contract/`)이 있다. 돌린 것은 host의 소프트웨어 검사(순수 Python, 모델 없음)까지다. 실제 가중치, 실제 backend, 두 프로세스 사이의 통신, 생성기가 만든 큰 세계는 NOT RUN이다. 독립 검토에서 나온 계약 검사의 빈 곳은 계약 수리에서 닫았고, 검토가 낸 반례를 고친 코드에 다시 돌려 모두 거부되는 것을 확인했다. 계약 코드가 아직 보지 않는 것은 §5의 「계약 검사」 줄에 있다. 판정 경로(runtime, 실행기, 채점 명령)는 아직 없다. 그 코드가 생기고 독립 검토를 마치기 전에는 판정용 실행을 하지 않는다.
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
- sealed 세계의 manifest 검사는 seed가 거기 적힌 봉인 hash에서 나왔는지만 본다. sealed 분할을 만들거나 읽는 코드는 `seal.verify_seal`을 직접 부르고, 기대 hash(사전 명세 본문의 정규 JSON hash)는 봉인 파일이 아닌 곳에서 가져온다. 봉인 파일과 기대 hash가 서로 맞는 것만으로는 그 세계가 그 봉인에서 나왔다고 할 수 없다(세계 hash는 `world_manifest.json`을 빼고 센다). 그래서 sealed 세계를 읽는 진입점은 확인한 봉인을 세계 manifest의 봉인 hash와 견주고(`seal.check_world_seal`), 채점은 run manifest의 봉인 hash, 분할, world_seed도 세계 manifest와 견준다. 봉인 인자를 받지 않는 명령은 sealed 세계를 열지 않는다. 그 함수는 정해졌고 코드에 아직 없다(채점 명령을 만드는 작업의 첫 단위).
- OPEN: 학습 에피소드, 형성 대본, 이웃 쌍, 짝지은 world의 파일 이름과 형식. 모델 역할이 제안하고 시험대 역할이 생성기의 확장 지점으로 받는다.
- 시점: schema는 시험대 MVP의 계약 task 뒤, 실제 생성은 생성기 task 뒤. 모델 역할은 확인 실험의 dev 반복과 P1-T06·T28 전에 필요하다.

### C2 대조 방식을 실행하는 인터페이스

- 정해진 곳: docs/18 §2.4·§4, docs/21 §8.1. 코드: [protocol.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/protocol.py)(봉투, op마다의 형식, 전이표), [registry.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/registry.py).
- runtime과의 통신은 stdio JSON-lines다. 요청은 `{"req_id","op","payload"}`, 응답은 `{"req_id","ok","data","usage","error"}`다. 투입의 끝은 명시 신호(`end_feed`)로 알린다. 줄의 경계는 byte `\n` 하나이므로 binary 스트림으로 읽는다.
- op는 16개, 상태는 셋(`before_session`, `feed_open`, `feed_closed`)이다. 어느 상태에서 어느 op를 받고 어디로 가는지는 코드가 표(`TRANSITIONS`, `REOPEN_TRANSITIONS`)로 갖고 `next_state`가 답한다. 실패한 요청은 상태를 바꾸지 않는다.
- 능력 표시의 이름은 `fork_probe`, `sleep`, `store`, `diff`, `reopen_feed`다(`vocab.CAPABILITIES`).
- **투입이 닫힌 뒤 다시 넣는 길.** state를 바꾸는 op(`experience_add`, `source_retract`, `source_replace`, `sleep`, `store`, `restore`)의 payload에 `reopen: true`가 있고 어댑터가 `reopen_feed`를 표시해야 한다. 하나라도 없으면 FEED_CLOSED다. 받으면 투입이 다시 열리므로 과제 전에 `end_feed`를 다시 보낸다. 같은 run이 칸 여럿을 이을 때 다음 칸의 투입이 이 길로 온다. 그래서 칸이 둘 이상인 run을 도는 군은 `reopen_feed`를 표시한다(시험대 MVP의 Transformer arm 둘도 표시한다. 표시가 없는데 칸이 둘 이상이면 runtime이 세션을 열 때 거부한다. runtime의 이 검사는 아직 없다). `store`는 조회(`ls`, `show`)도 이 규칙을 따른다.
- **새 조각 없이 칸을 넘기는 길.** 연이은 두 칸의 누적 조각 수가 같으면 다음 칸까지 넣을 조각이 없다. 요청에는 칸이 실리지 않으므로 runtime은 받은 조각 수만으로 이 경계를 알 수 없다. 그래서 투입이 닫힌 상태에서 `reopen: true`인 `end_feed` 하나로 칸을 넘긴다. 어댑터가 `reopen_feed`를 표시해야 하고, state는 바뀌지 않으며, 상태는 투입 닫힘 그대로다. runtime은 그 칸의 빈 투입 구간을 열고 닫는다(C3). 칸을 잇는 요청의 차례는 arm을 가리지 않는다: 새 조각이 있으면 `experience_add` 뒤 `end_feed`, 없으면 이 요청 하나다. 정해졌고 코드에 아직 없다(다음 작업에서 넣는다).
- `restore` 뒤의 상태는 저장할 때와 무관하게 투입 열림이다. `reopen_feed`가 없는 군에서 과제 뒤에 철회하려면 새 세션에서 `session_start` → `restore` → `source_retract` → `end_feed` → 과제의 순서로 간다.
- 요청과 응답은 만든 뒤 바뀌지 않는다. 만들 때 검사해 독립 사본을 갖고, `encode_line`이 보내기 직전에 다시 검사한다. 어느 payload에도 정답이나 정답 폴더의 자리가 없다.
- 응답은 요청과 대조한다(`Response.from_record(record, request)`): `req_id`, 묶음 답의 문항 id와 순서, 선택지 점수(`choice-pmi`에만 있고, 그 방식에서는 불가가 아닌 답마다 있다), 투입한 조각마다의 root ID와 순서, 철회·교체한 root ID, `session_start`의 군·arm·장치, `save`와 `restore`의 저장본 이름(이름을 생략한 요청에는 runtime이 정한 저장본으로 답한다), `models_check`의 모델 id와 요청이 고정한 revision(`base`가 `local:<id>@<revision>`일 때). 요청의 내용과 맞지 않는 성공 응답은 성공이 아니다.
- 정해졌고 코드에 아직 없는 대조(다음 작업에서 넣는다): `session_start` 응답의 `dtype`, `served_w`, 모델 id, 요청이 고정한 revision. `models_check` 응답의 장치, `dtype`, `served_w`(요청이 그 값을 줬을 때). 그래서 runtime은 요청받은 자리에 모델을 올리지 못하면 다른 값으로 성공을 답하지 않고 오류를 낸다.
- `usage`는 그 요청이 쓴 양이고 `state_bytes`만 끝난 때의 크기다. 정본은 장부다.
- 과제 구간에서 state가 바뀌지 않는다는 검사를 둔다. 과제 요청의 앞뒤 state digest가 다르면 runtime이 STATE_MUTATED로 세션을 버린다. state를 복사해 문항을 묻는 호출(`fork_probe`)을 프로토콜에 두고 장부에 `probe=true`로 따로 적는다. 이 행은 「답 생성 요청 수」에는 세지 않고 「모델 연산 전체 수」와 예산에는 센다.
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
- 다섯 행 모두 구간을 `(clock_id, segment_seq)`로 가리킨다. `clock_id`는 프로세스마다 새로 생기고, `segment_seq`는 시계마다 1부터 구간을 열 때마다 하나씩 는다. 칸(`tier`)은 `segment` 행에만 있고 다른 행은 자기 구간을 따라간다. 투입과 Sleep의 칸은 그 투입이 향하는 다음 과제의 칸이고 준비의 칸은 null이다. 칸은 파일 순서로 뒤로 가지 않는다. 같은 칸에 다시 투입할 때(철회·교체)만 시계의 `reopen_feed()`로 밝힌다.
- 칸은 프로토콜의 요청에 싣지 않는다. 실행기가 runtime에 주는 실행 설정이 렌더링과 칸 목록(작은 것부터, 칸마다 그 칸까지의 누적 조각 수)을 갖고, runtime은 받은 조각 수로 칸의 경계를 안다. 세계 없이 사용자가 바로 넣는 세션의 칸은 `in` 하나다. runtime은 아직 없다(다음 작업에서 만든다).
- **run의 읽기 방식.** 한 run은 읽기 방식 하나로 돈다(`gen`, `choice-gen`, `choice-pmi`). run은 (세계, arm, 렌더링, 모델, 읽기 방식) 하나의 실행이다. 예측 레코드에는 방식을 적는 자리가 없고 `gen`과 `choice-gen`의 예측은 꼴이 같으므로, 방식은 실행 설정으로 주어 run manifest에 봉인한다. runtime은 봉인된 방식과 다른 방식의 `ask`와 `task_batch`를 거부하고(`BAD_REQUEST`), 채점은 인자의 방식이 봉인된 값과 같은지 본다. 설정에 방식이 없는 run은 방식을 묶지 않고 채점에서 INVALID다. 정해졌고 코드에 아직 없다(채점 명령을 만드는 작업의 첫 단위).
- `call_index`는 run 전체에서 1부터 빠짐없이 센다. 재시작한 프로세스는 다음 번호를 이어받는다(`MeterRecorder`의 `next_call_index`).
- 투입 구간의 `state` 행은 입력마다 꼭 하나다(`input_index`가 1부터 이어진다). 다른 구간의 `state` 행은 `input_index`가 null이다. 넣을 조각이 없는 칸도 과제 앞에 빈 투입 구간을 열고 닫는다.
- `call_kind`로 종류를 나누고, backward가 섞이는 행에는 forward 수, backward 수, FLOPs 어림을 함께 적는다. 「모델 연산 전체 수」는 행의 수다. `Backend.autograd` 블록 하나는 안의 forward가 몇 번이든 한 행이다.
- 구간은 투입(`feed`), 과제(`task`), Sleep(`sleep`. 투입에 귀속), 준비(`prep`. 바깥 loop와 적응 arm의 학습. 따로 보고)다. 보고의 `feed` 값은 Sleep을 이미 포함하므로 `sleep`과 더하지 않는다.
- 쓰기 step과 store 이동의 합계는 `write` 행과 `store` 행에서만 세고, store 층별 bytes는 `state` 행에 적는다. 같은 뜻의 `ext` 칸은 합계에 들지 않으므로 겹쳐 적지 않는다. 학습 군의 나머지 값(loop 수, depth, 적재 지연, 판정의 경우)은 nullable 확장 칸 `ext`에 자리가 있지만 `Meter`에 받는 인자가 아직 없다.
- **칸별 값**(`tier_values`): 증분은 그 칸의 투입과 과제이고, 누적은 작은 칸부터 그 칸까지의 투입(그 가운데 Sleep)이다. 과제와 준비에는 누적이 없다. 합이 아닌 값(최댓값, 분위수)은 그 범위의 행에서 다시 센다.
- **완전성.** 값을 내는 함수와 예산 판정은 끝난 run의 장부만 받는다(`complete=True`가 기본값). 아니면 LEDGER_MISMATCH다. 보는 것: 빈 장부, run이 둘, `call_index`의 빈자리와 겹침, `segment` 행이 없거나 둘인 구간, 칸의 후퇴, 투입 없이 과제가 있는 칸, 과제 없이 투입만 있는 칸, 투입 구간의 `state` 행 수와 순번, `clock_id`마다 `segment_seq`가 1부터 차례로 이어지지 않는 것(호출이 없는 구간은 `segment` 행 말고 흔적이 없어 번호로만 안다). 끝난 run의 장부를 청하면서 열린 구간도 받으라고 하면(`complete`와 `open_segments`를 함께) BAD_REQUEST다.
- **완전성이 보지 못하는 것.** 그 밖의 행 손실이다: 투입 구간 밖의 `state` 행, 마지막 `call` 행, `store`·`write` 행, 어느 시계의 끝에서 통째로 빠진 구간(뒤쪽 칸 전체가 그렇다. 가운데 구간이 빠진 것은 번호로 잡는다). 끝난 뒤에 잃은 행은 run이 끝날 때 적은 hash(`ledger.tsv`의 `metrics_sha256`, run 폴더의 `DONE`에 적힌 파일 hash)와 합계 대조(`check_report`)로 잡는다. 쓰는 도중에 잃은 행은 runtime이 세션을 닫을 때 파일을 다시 읽어 센 값(`budget_values`)을 자기가 세어 온 사용량과 견주어 잡는다(runtime은 다음 작업에서 만든다).
- **`ledger.tsv`.** run마다 한 줄이고 합계 열은 run 전체의 값이다. 각 줄이 앞 줄의 sha256을 갖는 사슬이고, 끝 줄의 삭제와 변경은 `ledger_head`를 밖에 적어 두어야 잡힌다(끝 줄에는 그것의 hash를 가진 다음 줄이 없다). `tiers`는 과제 구간이 있는 칸, `task_score`는 `<칸>:<종류>=correct/scored/n`을 쉼표로 잇고 칸 사이를 `;`로 이은 것이다. 칸별 비용은 줄에 없고 `metrics_sha256`이 가리키는 파일에서 다시 센다. 같은 `run_id`는 한 번만 붙으므로 줄은 채점 뒤에 붙인다. FAILED와 INVALID인 run도 줄을 남기고(실패한 run이 사라지면 성공한 run만 보인다), INVALID에는 점수를 적지 않는다. 장부가 깨진 FAILED·INVALID 줄은 계산 열과 점수를 비운다.
- **줄 하나의 검사**(`check_ledger_row`). 붙일 때와 읽을 때 모두 보고, `build_ledger_row`가 만들 수 없는 줄을 받지 않는다. 거부하는 것: OK인 줄에서 비면 안 되는 열(칸, `metrics_sha256`, 점수, 답 생성 요청 수, 투입과 과제의 호출·token·wall 열)이 빈 것, 점수의 칸이 `tiers`와 다른 것, 한 칸에 같은 종류가 둘인 것, `correct <= scored <= n`이 아닌 것, INVALID인 줄이나 칸이 없는 줄에 점수가 있는 것. 거부할 줄은 파일에 손대기 전에 거부한다. 정해졌고 코드에 아직 없는 것(다음 작업에서 넣는다): 점수가 적힌 줄에는 `result_sha256`이 있어야 한다.
- **물은 문항과 채점한 문항의 대조.** 채점기는 장부를 보지 않으므로 예측과 물어야 할 문항에서 함께 빠진 문항을 모른다. 그래서 OK인 줄을 만들 때(`build_ledger_row`) 과제 구간에서 물은 문항(`asked_items`. probe가 아닌 `call` 행의 문항 id)과 채점 결과의 문항을 칸마다 대조한다. 물은 문항은 모두 그 칸의 결과에 있어야 한다. 결과의 문항은 옮긴 것(`carried`. C4)과 unavailable을 빼고 모두 물은 문항이어야 한다. 옮겼다고 밝힌 문항은 그 칸에서 묻지 않았고 그 칸의 결과에 있어야 한다. 과제 구간의 probe가 아닌 호출이 문항 id를 적지 않았으면 물은 문항을 다 알 수 없으므로 OK인 줄을 만들지 않는다. 재질문은 물은 문항의 집합을 바꾸지 않는다. FAILED와 INVALID인 줄에서는 이 대조를 하지 않는다. 정해졌고 코드에 아직 없는 것(다음 작업에서 넣는다): 옮겼다고 밝힌 문항은, 그 칸의 결과에서 unavailable인 것을 빼고, 같은 run의 더 작은 칸에서 물은 문항이어야 한다.
- **예산**은 run 전체에 건다. 칸마다의 상한은 없다. 준비 구간도 든다.

| 항목 | 거는 값 |
|---|---|
| `calls` | 「모델 연산 전체 수」(모든 구간) |
| `tokens_in`, `tokens_out` | 같은 행의 논리 입력 token, 출력 token의 합 |
| `state_bytes` | `state` 행에 적힌 크기의 최댓값(끝값이 아니다) |
| `tool_calls` | 도구 호출 수(거부된 것도 센다) |
| `wall_ms` | `segment` 행의 wall의 합 |

- 예산 판정의 말은 넷이다: 「상한 없음」(`NO_LIMIT`), 「통과」(`WITHIN`), 「초과」(`EXCEEDED`), 「판정 전」(`PENDING`). 끝나지 않은 run(`complete=False`)의 판정은 「초과」나 「판정 전」뿐이다. 모든 항목에서 정확한 합과 상한의 정확한 값을 견주고 double로 옮기지 않는다(2^53을 넘는 정수 상한과 소수의 합에서도 맞다). 상한과 같으면 통과다. 돌려주는 사용량(`budget_values`, 판정의 `values`)은 표시용이고 판정은 `status`와 `exceeded`에 있다. 파일에 쓸 수 없는 실수 상한(`1e23` 등)은 받지 않는다. 상한에서 멈추기(BUDGET_EXCEEDED)와 파일 쓰기는 runtime의 일이다.
- 계정에서 나온 값은 추적 파일에 넣지 않는다.
- 보고서는 「답 생성 요청 수」와 「모델 연산 전체 수」를 나란히 낸다. Transformer 방식의 「LLM 호출 수」와 같은 줄에 놓는 값은 「모델 연산 전체 수」다. OPEN: 사용자 확인 전이다(USER 2026-12-02가 정한 다섯 값 가운데 하나의 정의다).
- 시점: schema는 계약 task 뒤. 모델 역할은 P1-T01·T03 전에 필요하다.

### C4 채점을 부르는 방법

- 정해진 곳: docs/18 §3.5, data-spec §8. 코드: [scoring.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/scoring.py), [matching.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/matching.py), [prompt.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/prompt.py), [askback.py](/home/jimmy/repos/full-continual-learning/fcl/contracts/askback.py). `fcl-eval score` 명령의 본체는 아직 없다(인자, 레코드, 채점 함수 `score_run`까지 있다).
- 채점은 runtime과 다른 프로세스다: `fcl-eval score --run-dir … --oracle-dir … --mode …`. runtime은 정답 폴더의 경로를 받지 않는다. `--oracle-dir`은 세계 폴더의 `oracle/`을 가리키고, 채점기는 그 상위 폴더를 세계 폴더로 읽는다(문항, 이름, 칸마다의 문항, 세계 hash). 폴더의 이름이 `oracle`이 아니거나 상위가 세계 폴더가 아니면 인자 오류다(명령의 본체와 함께 만든다). 모델 역할 전용 채점은 같은 정답 폴더를 읽는 확장 명령으로 둔다.
- **입력**은 run 폴더의 `outputs/predictions.jsonl`이다. (문항, 칸)마다 한 줄이고, 재질문했으면 그 답을 채점한다. 예측 레코드는 `logprobs_by_option`과 `ask_back_struct`의 key가 꼭 있어야 한다(null 가능). ask 응답에서는 두 key를 뺄 수 있으므로 옮길 때 null로 채운다.
- **결과 레코드**(`result.json`)에는 `run_id`, `world_hash`, 읽기 방식, 렌더링, `status`와 `grade`(판정하는 쪽이 준다), `ledger_match`, `invalid_reasons`, 문항마다의 결과 `items`, 칸마다의 `tiers`가 있다. `tiers/<칸>`은 `by_type`, `askback`, `secondary`(종류를 합친 값은 여기에만), `required`(물어야 할 문항 수), `missing`(빠진 문항 id)이다. 칸끼리는 합치지 않는다. `askback`에는 답 가능 문항에서 값 하나를 답하면서 보류 문구를 붙인 답의 수와 비율(`hedged_answers`, `hedged_answer_rate`. 분모는 채점한 답 가능 문항 수)이 있다. 정답률은 그대로 두고 여기에서만 드러낸다(§5의 C4 줄).
- `by_type/<종류>`의 `n`은 받은 예측 수, `scored`는 정답률의 분모(`n`에서 unavailable과 INVALID를 뺀 수. 형식 실패와 답 가능 문항의 보류는 분모에 남는다), `correct`는 정답 수다(되묻기 문항은 옳은 보류의 수).
- **채점의 판정용 경로는 `score_run`이다.** 그 세계의 문항 레코드 전부, 예측, 그 세계의 사람 이름, run이 돈 칸의 이름을 받는다. 칸마다 물어야 할 문항은 `files.cell_item_ids`로 스스로 구하고, 예측마다 그 칸의 정답으로 가른 뒤 집계한다. 매칭 결과를 밖에서 받지 않으므로 다른 칸의 정답으로 얻은 판정이 섞일 수 없다. `aggregate`는 매칭 결과를 믿는 낮은 층의 함수이고 판정에 직접 쓰지 않는다.
- 예측이 빠진 문항이 하나라도 있으면 run이 INVALID이고 사유는 `MISSING_ITEMS`다. 답하지 못한 문항도 `unavailable`로 줄을 남긴다. `score_run`이 오류로 치는 것: 그 칸에서 묻지 않는 문항의 예측, run이 돌지 않은 칸의 예측, 같은 (문항, 칸)의 예측 둘, 물을 문항이 없는 칸, id가 같은 문항 레코드 둘, 값 영역이 사람 이름인 문항의 선택지가 받은 사람 이름에 없는 것(다른 세계의 이름). `status`가 PASS인데 빠진 문항이나 다른 INVALID 사유가 있어도 오류다: 판정하는 쪽은 채점 전에 PASS를 줄 수 없다.
- **판정의 값.** 결과 상태(PASS, FAIL, INCONCLUSIVE, BLOCKED, NOT RUN)는 미리 정한 조건에 대한 판정이고 등급은 주장 단위로 준다([08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) §8, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §3). `fcl-eval score`는 그런 조건을 갖고 있지 않으므로 판정하지 않는다: 모든 결과에 NOT RUN과 등급 0을 적고 인자로 바꿀 수 없다. run을 근거로 쓸 수 있는지는 결과 상태가 아니라 따로 드러낸다(INVALID 사유, `ledger_match`, 가중치의 출처, 코드 상태). 사전에 등록한 기준으로 판정하는 실험처럼 조건을 가진 쪽은 `RunState`에 그 값을 준다. 주장 단위의 판정을 보고서에 싣는 방법은 P0-2의 보고 단계에서 정한다(§5).
- **문항 결과의 자기 일관성.** 결과 레코드의 문항마다 범주, 하위 구분, 값의 수, 표지가 매칭 규칙의 갈래 하나와 맞아야 한다(갈래의 표는 `scoring.py`에 있다). 맞지 않는 결과 레코드는 `check_result`가 거부하고, 결과를 쓰고 읽는 함수와 장부 줄을 만드는 함수가 모두 그것을 부른다.
- **앞 칸의 예측 옮기기.** `base`와 `oracle-ctx`는 앞 칸에서 물은 문항을 뒤 칸에서 다시 묻지 않는다(docs/18 §8.1). 그 문항의 요청(prompt와 생성 설정)이 앞 칸과 byte 단위로 같을 때만 앞 칸의 예측을 뒤 칸의 예측으로 옮기고, 다르면 그 칸에서 다시 묻고 호출로 센다. 채점은 뒤 칸의 예측이 있어야 하고(없으면 빠진 문항이다) 옮긴 예측을 뒤 칸의 정답으로 가른다.
- 옮긴 예측을 두는 자리: runtime이 쓰는 `outputs/predictions.jsonl`에는 넣지 않는다. 그 파일은 runtime이 실제로 받은 답만 담고, run이 끝날 때 hash가 굳는다. 실행기가 run이 끝난 뒤 run 폴더에 옮긴 기록(문항, 칸, 가져온 칸)을 따로 남긴다. 채점기는 옮긴 줄마다 두 칸의 요청을 세계 파일에서 다시 만들어 byte 단위로 같은지 확인한 뒤 앞 칸의 예측을 뒤 칸의 예측으로 놓고 채점하고, 결과에 그 기록의 sha256을 싣는다(결과 레코드의 선택 key `carried_sha256`. 옮긴 문항이 없으면 key가 없다). 어긋나면 그 run은 INVALID다. 한 칸의 문항이 모두 옮길 수 있는 것이면 옮기지 않고 그 칸에서 모두 다시 묻는다(과제 구간에는 질문이 하나 이상 있어야 하고, 장부는 결과의 칸이 과제 구간이 있는 칸과 같기를 요구한다). 장부 줄을 만들 때는 옮긴 문항을 `carried`로 밝힌다(C3). 옮긴 문항이 있는데 결과에 `carried_sha256`이 없거나 그 반대면 장부 줄을 만들지 않는다(`LEDGER_MISMATCH`). 「가져온 칸」은 runtime이 그 문항을 실제로 물은 칸이다(옮겨서 생긴 중간 칸이 아니다). 결과의 그 key와 장부의 그 대조는 정해졌고 코드에 아직 없다(채점 명령을 만드는 작업의 첫 단위). 옮기는 코드와 그 기록의 파일은 같은 작업에서 만든다.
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
- 메서드(`GroupAdapter`): 능력 표시(`capabilities`), state digest(`state_digest`)와 아래 표의 것. 능력이 없는 군도 `fork_probe`, `diff`, `sleep`을 정의하고 `super()`의 것을 부른다(UNSUPPORTED_OP). `store`는 store가 있는 군만 정의한다.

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

- state를 바꾸는 메서드는 `StateChange`(크기와 기록)를 돌려주고 runtime이 크기를 적는다. 새로 넣은 것이 없는 `end_feed`는 state를 바꾸지 않는다. 철회·교체 뒤의 digest는 빈 state에 남은 조각을 차례로 넣은 것과 같다(생성물이 있는 arm의 비결정성은 따로 표시한다).
- **arm manifest.** 군은 arm의 설정을 JSON으로 쓸 수 있는 값으로 내놓는다(`arm_manifest`. `open_session` 뒤에 부른다. 예: prompt 틀의 hash, 최대 출력 token, 멈춤 규칙, 재질문 상한). runtime은 그것을 정규 JSON으로 쓴 bytes의 sha256(`hash_obj`. 수가 십진 문자열이 되는 hash용 규칙이고 파일용 `json_bytes`가 아니다)을 `session_start` 응답과 run manifest의 `arm_manifest_sha256`에 싣는다. hash를 내는 함수는 계약에 하나만 두고 runtime, 채점, 시험이 같이 쓴다. 채점 쪽이 설정을 다시 만들 수 있는 군(지금은 transformer)은 그 함수로 다시 계산해 run의 값과 견준다. 정해졌고 코드에 아직 없다(채점 명령을 만드는 작업의 첫 단위): 지금 프로토콜은 그 hash를 응답에 요구하지만 어댑터에 그것을 주는 자리가 없다.
- backend(`Backend`): `spec`, `abilities`, `model_record`, `count_tokens`, `generate`, `loglik`, `activations`, `autograd`, `attach_delta`, `replace_delta`, `detach_delta`, `kv_cache_tokens`, `drop_kv_cache`. 계량기를 받아야 열리고(`OpenBackend`) 모델 호출을 스스로 적는다. 모듈을 직접 쓰는 자리는 `autograd` 하나다. 임베딩 메서드는 아직 없다. 정해졌고 코드에 아직 없는 것(다음 작업에서 넣는다): backend가 모델의 최대 context 길이(`model_max_context`)와 가중치의 출처(`weights_origin`. 고정한 revision의 가중치인지 무작위 초기화인지. 값은 `vocab.WEIGHTS_ORIGINS`)를 밝힌다. 무작위 초기화로 돈 run은 manifest에 그렇게 남는다. 그런 run은 경로만 확인하는 리허설이고 판정용 결과가 아니다.
- 계량기(`Meter`)의 메서드는 다섯이다: `call`, `write_step`, `store_move`, `tool_call`, `state`. 행과의 대응은 C3의 표다. 어느 문항이나 조각인지는 runtime이 문맥으로 정하므로 군이 적지 않는다. 군은 BUDGET_EXCEEDED를 잡지 않는다.
- state digest(`digest_state`)는 답에 영향을 주는 것 전부를 덮는다: 본문, 논리적 순서, 세션 경계의 패턴(어느 조각이 새 세션의 첫 조각인가), 자료형 표지(조각, 생성한 글, bytes, 일반 mapping을 구별한다). 시각, 관리용 순번, 세션의 이름은 넣지 않는다. 논리적 순서의 조각은 목록 하나에 담는다. 다른 값에 든 시각·경로·순번은 군이 뺀다.
- 시험대 역할이 요구하는 것: 모든 호출, 학습 step, store 이동은 주입받은 계량기를 거친다(계량기는 backward, 쓰기 step, store 이동을 받는다). 정답 폴더에 접근하지 않는다. 만든 내용에는 `origin="generated"`를 붙인다(`GeneratedText`로 감싼다). 계약 테스트를 실제 가중치로 통과한다.
- 모델 역할이 요구하는 것: backend는 autograd가 되는 PyTorch 모듈을 넘겨준다(추론 전용 경로로는 모델 역할의 군이 들어올 수 없다). 장치와 dtype은 세션을 여는 요청으로 고르고 manifest에 남긴다. 은닉 상태와 FFN 활성을 읽을 수 있어야 하고, 변화량이 바뀌면(얹기, 바꾸기, 떼기, `autograd`를 나갈 때) KV cache를 무효로 한다. 모델 역할이 쓰는 세계에서는 Transformer arm도 같은 backend와 같은 dtype으로 돈다.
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
| C2 계약 요청 | `session_start` 응답의 `dtype`·`served_w`·모델 id·고정한 revision과 `models_check` 응답의 장치·`dtype`·`served_w`를 요청과 대조하는 것. 넣기로 정했고(C2) 코드에 아직 없다 | 다음 작업(runtime을 만드는 작업의 첫 단위) |
| C2 계약 요청 | 새 조각 없이 칸을 넘기는 요청(`reopen: true`인 `end_feed`). 넣기로 정했고(C2) 코드에 아직 없다 | 다음 작업(같은 단위) |
| C3 계약 요청 | 옮긴 문항이 더 작은 칸에서 물은 문항인지의 대조와, 점수가 적힌 줄의 `result_sha256`. 넣기로 정했고(C3) 코드에 아직 없다 | 다음 작업(같은 단위) |
| C5 계약 요청 | backend가 밝히는 `model_max_context`와 `weights_origin`. 넣기로 정했고(C5) 코드에 아직 없다 | 다음 작업(같은 단위) |
| C4 계약 요청 | 결과 레코드의 선택 key `carried_sha256`과, 옮긴 문항이 있는 줄이 그 key를 가졌는지의 장부 대조. 넣기로 정했고(C4) 코드에 아직 없다 | 채점 명령을 만드는 작업의 첫 단위 |
| C5 계약 요청 | 군이 arm의 설정을 내놓는 메서드(`arm_manifest`)와 그 hash를 내는 함수. 넣기로 정했고(C5) 코드에 아직 없다 | 채점 명령을 만드는 작업의 첫 단위 |
| C3 계약 요청 | run의 읽기 방식을 실행 설정으로 받아 run manifest에 봉인하고 다른 방식의 요청을 거부하는 것. 넣기로 정했고(C3) 코드에 아직 없다 | 채점 명령을 만드는 작업의 첫 단위 |
| C1 계약 요청 | sealed 세계의 manifest를 확인한 봉인과 견주는 함수(`seal.check_world_seal`). 넣기로 정했고(C1) 코드에 아직 없다 | 채점 명령을 만드는 작업의 첫 단위 |
| C2·C4 미룸 | 물은 질문의 본문과 넣은 조각의 글이 그 세계의 것인지의 대조. Transformer 군은 채점이 입력 글을 세계 파일에서 다시 만들어 원시 출력의 hash와 견준다. 입력 글을 다시 만들 수 없는 군은 runtime이 요청과 조각의 hash를 남기는 자리가 있어야 한다 | P1의 계약 보충 |
| C4 | 주장 단위의 판정(결과 상태와 등급)을 보고서에 싣는 방법. 지금 `fcl-eval score`는 판정하지 않고 NOT RUN과 등급 0만 적는다 | P0-2의 보고 단계 |
| C5 계약 요청 | 생성 결과(`Generation`)에 상위 k log-prob와 멈춤 규칙을 싣는 자리. 코드에 아직 없다 | 넣을지와 꼴을 정해야 한다 |
| C3 계약 요청 | 철회·교체로 state를 다시 만든 뒤의 크기를 장부에 싣는 행. 투입 구간의 `state` 행은 입력마다 하나뿐이라 지금은 자리가 없다 | 넣을지와 꼴을 정해야 한다 |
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

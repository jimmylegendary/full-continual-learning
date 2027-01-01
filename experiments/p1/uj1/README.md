# UJ1의 E2E와 천장·바닥 보고

**상태:** 실제 가중치의 HOPE 여정은 **NOT RUN**이다. 기본 arm 순서는 `base,ctx-full,hope,hope-nosleep,mel-full`이다. 무작위 초기화 소형 CPU 모델의 `hope-nosleep` 실행은 배선과 기록의 확인이지 근거 판정이 아니다.

이 폴더의 명령은 둘이다. 여정과 천장의 뜻은 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)의 6.4절, 8.1절, 8.3절에 있다.

- [run_uj1.py](/home/jimmy/repos/full-continual-learning/experiments/p1/uj1/run_uj1.py): UJ1의 ①, ②, ④, ⑪을 arm마다 실제 명령으로 돌고 채점한다. dev-A의 첫 세계 하나, 관측 렌더링(obs), in 칸이다. `hope-nosleep`은 분리된 두 script process에서 저장·복원, 재질문, source 철회·교체, 마지막 과제까지 돈다.
- [ceiling_floor.py](/home/jimmy/repos/full-continual-learning/experiments/p1/uj1/ceiling_floor.py): 채점한 `base`(바닥)와 `ctx-full`의 수를 나란히 싣는다. 천장의 칸은 NOT RUN이다.

## 준비

1. **모델 폴더와 기반의 이름.** 고정한 revision의 파일이 든 폴더를 `--model-dir`에, 그 이름 `local:<모델 id>@<revision>`을 `--base`에 준다. **실제 가중치에서는 `--model-dir`과 `--base`를 함께 바꾼다.** 하나만 바꾸면 명령이 거부한다. 고정한 모델과 revision의 표(`PINNED_MODELS`)는 [loader.py](/home/jimmy/repos/full-continual-learning/fcl/runtime/backend/loader.py)에 있다.
2. **깨끗한 commit.** `git status --porcelain`의 출력이 비어 있어야 한다. 커밋하지 않은 코드로 돈 run은 INVALID로 닫힌다.
3. **결과 폴더.** 저장소와 모델 폴더의 밖이고 아직 없는 폴더다. 환경 변수 `FCL_RESULTS_DIR`이 있으면 그 아래여야 한다.
4. **등록표.** 아래 블록의 둘째 명령이 등록표의 상태를 말한다. 기본 등록표는 hope-only다. 현재 hope-only 표에서 `hope`는 `ARM_NOT_AVAILABLE`, `mel-full`은 `GROUP_NOT_AVAILABLE`로 NOT RUN이다. 기본 5-arm 실행은 `hope-nosleep`을 실행하므로 무작위 초기화 rehearsal 전용이다. 고정 가중치 절차에서는 `--arms base,ctx-full,hope,mel-full`을 명시한다. 닫힌 표에서는 세 HOPE/Melete arm이 모두 `GROUP_NOT_AVAILABLE`이고, both-open 표에서는 `mel-full`이 PLACEHOLDER다.

걸리는 시간은 정하지 않았다. 재지 않았다.

## 명령의 차례

저장소의 최상위 폴더에서 부른다. `MODEL`, `BASE`, `OUT`의 값만 바꾼다. 종료 코드가 적힌 것과 다르면 거기서 멈춘다.
이 절차에 적힌 종료 코드로 끝난 실행의 폴더만 보고에 쓴다.

```bash
MODEL=<모델 폴더>
BASE=local:<모델 id>@<revision>
OUT=<새 결과 폴더>
export PYTHONDONTWRITEBYTECODE=1

# 모델 파일이 고정한 것인가. 예상 종료 코드: 0
.venv/bin/fcl models check --base "$BASE" --model-dir "$MODEL"

# 등록표가 열렸는가. 예상 종료 코드: 0
.venv/bin/python -m fcl.model.groups.binding

# 재료의 보고. 예상 종료 코드: 4 (sealed와의 대조가 NOT RUN이다)
.venv/bin/python -m fcl.model.data_ext --tokenizer "$MODEL" --out "$OUT/data"

# 고정 가중치 E2E. 예상 종료 코드: 4 (hope와 mel-full은 NOT RUN)
.venv/bin/python -m experiments.p1.uj1.run_uj1 --model-dir "$MODEL" --base "$BASE" \
  --out "$OUT/uj1" --arms base,ctx-full,hope,mel-full

# 천장·바닥. 예상 종료 코드: 0
.venv/bin/python -m experiments.p1.uj1.ceiling_floor \
  --run "$OUT/uj1/runs/uj1-base" --run "$OUT/uj1/runs/uj1-ctx-full" \
  --world-dir "$OUT/uj1/world" --out "$OUT/ceiling-floor"

# 원장: base의 줄. 예상 종료 코드: 0
.venv/bin/fcl-eval ledger append --run-dir "$OUT/uj1/runs/uj1-base" \
  --oracle-dir "$OUT/uj1/world/oracle" --ledger "$OUT/ledger.tsv"

# 원장: ctx-full의 줄. 예상 종료 코드: 0
.venv/bin/fcl-eval ledger append --run-dir "$OUT/uj1/runs/uj1-ctx-full" \
  --oracle-dir "$OUT/uj1/world/oracle" --ledger "$OUT/ledger.tsv"

# 원장의 사슬. 예상 종료 코드: 0
.venv/bin/fcl-eval ledger verify --ledger "$OUT/ledger.tsv"
```

- 둘째 `append`가 낸 「끝 hash」를 원장 밖에 적어 둔다. 마지막 명령에 `--expected-head <끝 hash>`를 더하면 끝 줄까지 확인한다.
- 이 고정 가중치 선택의 E2E 원장 `uj1/ledger.tsv`에는 `base`, `ctx-full` 두 줄이 있다. 저장소에 넣을 원장도 이 두 줄만 담는다. 무작위 초기화 기본 5-arm rehearsal에서는 `hope-nosleep` 줄이 하나 더 생긴다.
- 천장·바닥의 종료 코드 4는 짝이 없어 합에서 빠진 조건이 있다는 뜻이다. 이 차례에서는 나오지 않아야 한다. 2는 거부이고 출력 폴더가 생기지 않는다.
- 세계, 렌더링, 칸을 늘린 표는 그 run마다 `--run`을, 세계마다 `--world-dir`을 되풀이해 준다. 그 run을 어떤 묶음으로 돌지는 아직 정하지 않았다.

## HOPE 무작위 초기화 CPU rehearsal

코드의 깨끗한 사본에서 실행한다. 무작위 초기화 소형 모델을 먼저 만들고, 단독 결과 폴더와 기본 실행 결과 폴더를 각각 새로 둔다. 두 UJ1 호출은 각각 다른 `--out`을 쓴다.

```text
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=2
MODEL=<새 모델 폴더>
BASE=local:fcl-tests/random-init-tiny
OUT_SINGLE=<단독 실행의 새 결과 폴더>
OUT_DEFAULT=<기본 실행의 새 결과 폴더>

.venv/bin/python -m tests.p0.tiny_model --out "$MODEL" --seed 0 --world-names

# hope-nosleep만 실행. 예상 종료 코드: 0
.venv/bin/python -m experiments.p1.uj1.run_uj1 --model-dir "$MODEL" \
  --base "$BASE" --device cpu --out "$OUT_SINGLE" --arms hope-nosleep

# 기본 5-arm. 예상 종료 코드: 4
.venv/bin/python -m experiments.p1.uj1.run_uj1 --model-dir "$MODEL" \
  --base "$BASE" --device cpu --out "$OUT_DEFAULT"
```

기본 실행은 `base`, `ctx-full`, `hope-nosleep`에서 PASS하고 `hope`는 `ARM_NOT_AVAILABLE`, `mel-full`은 `GROUP_NOT_AVAILABLE`로 NOT RUN이다. 따라서 기본 종료 코드는 4다. 단독 `hope-nosleep`에서 여덟 CHECK가 모두 PASS하면 종료 코드는 0이다.

두 HOPE script의 순서는 시작·투입·닫기·질문·저장·중단, 이어받기·복원·닫기·같은 질문·전체 과제·철회·교체·닫기·전체 과제·중단이다. `source_retract`는 A, `source_replace`는 남은 B와 새 root C를 쓴다. 교체 파일은 고정 문장 바이트이며 세계 stream은 바꾸지 않는다. 저장본과 중단 event의 snapshot, bundle hash, state digest가 맞고, 재개 뒤 자동 복원과 명시적 복원이 같은 `kept`와 digest를 써야 한다.

score, ledger append, ledger verify는 자식 명령으로 실행한다. 결과 상태는 `NOT RUN`, grade는 0이어도 UJ1 배선 PASS와 별개다. score metadata는 `weights_origin=random-init`, `rehearsal=true`, `interim=false`, `question_match=true`를 기록한다. 철회·교체로 `stream_match=false`, rebuild 차이, `weights_origin`과 `stream_match` blockers가 생기는 것이 이 경로의 예상값이다.

`model_records.jsonl`의 DONE hash, `metrics.jsonl`과의 `check_against_ledger`, source ledger의 add/retract/replace, 두 rebuild와 두 model `feed-end`, 연속 seq, optimizer step, 경험 시계와 Sleep 시계도 함께 대조한다. 실제 답의 정답률은 PASS 기준이 아니다.

## 확인할 칸

| 파일(결과 폴더 기준) | 칸 | 맞는 값 |
|---|---|---|
| `uj1/runs/uj1-base/score_meta.json`, `uj1/runs/uj1-ctx-full/score_meta.json` | `weights_origin` | `pinned-revision`. `random-init`이면 근거가 아니다 |
| 같은 두 파일 | `code_dirty` | false |
| 같은 두 파일 | `evidence_blockers` | 비어 있다. 이름이 있으면 그 조건이 근거 자격을 막은 것이다 |
| `uj1/uj1_result.json` | `arms`의 `base`와 `ctx-full`의 `status` | `PASS`. 배선이 맞다는 뜻이고 답이 맞다는 뜻이 아니다 |
| `OUT_DEFAULT/uj1_result.json` | `arms.hope` | `ARM_NOT_AVAILABLE`로 `NOT RUN` |
| `OUT_DEFAULT/uj1_result.json` | `arms.mel-full` | `GROUP_NOT_AVAILABLE`로 `NOT RUN` |
| `OUT_DEFAULT/uj1_result.json` | `arms.hope-nosleep` | 기본 tiny rehearsal에서 `PASS` |
| `uj1/uj1_result.json` | `code`의 `commit` | 준비에 쓴 commit |
| `uj1/uj1_result.json` | `world`의 `asked_type` | `transfer`일 때만 ④가 새 개체의 질문이다. 아니면 질문 하나의 배선까지다 |
| `ceiling-floor/ceiling_floor.json` | `rehearsal` | false |
| `ceiling-floor/ceiling_floor.json` | `not_run` | 비어 있다 |
| `data/report.json` | `audit`의 `failed`와 `leaks_zero` | 0과 true |
| `OUT_DEFAULT/runs/uj1-hope-nosleep/model_records.jsonl` | DONE hash와 metrics 대조 | hash 일치, `check_against_ledger` 통과 |
| `OUT_DEFAULT/runs/uj1-hope-nosleep/score_meta.json` | stream/question 비교 | rebuild로 `stream_match=false`, `question_match=true` |

`evidence_blockers`에 올 수 있는 이름은 `invalid_reasons`, `ledger_match`, `weights_origin`, `code_dirty`, `code_source`, `done_status`, `interim`, `stream_match`, `question_match`다. 뜻은 [22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md)의 C4에 있다.

## 저장소에 넣는 것과 넣지 않는 것

넣는 것

- `base`와 `ctx-full`의 원장 줄(`ledger.tsv`)과 그 끝 hash.
- 요약: `ceiling_floor.json`, `ceiling_floor.txt`, `uj1_result.json`, `data/report.txt`.

원장의 줄은 앞 줄의 hash를 갖고 있어 손으로 옮기면 사슬이 끊긴다. 저장소의 원장에 이어 붙일 때는 같은 `append` 명령의 `--ledger`를 그 파일로 준다. 저장소의 원장 파일은 아직 없고, 언제 만들지는 정하지 않았다. 원장의 phase 칸은 지금 P0으로 적힌다.

넣지 않는 것

- **빈 자리(`mel-full`)의 원장 줄을 저장소의 원장에 붙이지 않는다.** 원장은 arm과 run을 기록한다. 빈 자리는 run 폴더의 표지로 확인한다.
- 원시 run 폴더. 출력과 저장본이 들어 있다.
- 세계의 정답(`uj1/world/oracle/`, `data/worlds/`의 `oracle/`).
- 모델 파일.

## 말할 수 있는 것과 없는 것

말할 수 있는 것(위의 칸이 모두 맞을 때)

- `base`와 `ctx-full`이 실제 가중치로 세션을 열고, 조각을 받고, 답하고, 저장한 뒤 다른 process에서 이어졌다.
- dev-A의 세계 하나, obs, in 칸에서 바닥과 `ctx-full`의 정답 수가 이 값이었다.
- 기본 무작위 초기화 rehearsal에서 `hope-nosleep`의 두 process, 저장·복원·source rebuild, 채점·원장·모델 기록 경로가 계약을 통과했다. 이것은 근거 자격이나 답의 품질을 뜻하지 않는다.

말할 수 없는 것

- 두 군의 결과. 고정 가중치 명령은 `hope`와 `mel-full`을 NOT RUN으로 둔다. 무작위 초기화 rehearsal의 `hope-nosleep` PASS는 작동 경로의 확인이지 성능·근거 판정이 아니다.
- 천장. 근거 조각만 주는 arm(`oracle-ctx`)이 아직 없어 NOT RUN이다. 다른 arm의 수로 대신하지 않는다.
- 통과와 미달. 임계는 자리표시라 판정하지 않는다.
- transfer와 unknown의 성적. 정보를 읽지 않아도 풀리는 문항이 있어 두 과제의 점수는 근거로 쓰지 않는다.
- 분량에 따른 학습곡선. 칸마다 답할 수 있는 문항의 집합이 다르다.
- dev-A의 나머지 세계, dev-B, sealed. 돌지 않았다.

# P0-1 종료 gate: 실제 명령으로 UJ0 ①~⑦

**상태:** 2026-12-30에 실제 가중치와 실제 tokenizer(SmolLM2-135M-Instruct)로 원격의 CPU 인스턴스에서 한 번 돌아 PASS다. 값은 [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-30-exit-gate/README.md)에 있다. GPU로는 **NOT RUN**이다. **무작위 초기화 소형 모델의 리허설은 종료 gate가 아니다.** 리허설이 통과해도 답의 품질, 실제 tokenizer에서의 이름 규칙, GPU의 동작은 알 수 없다.

[run_gate.py](/home/jimmy/repos/full-continual-learning/experiments/p0/gate/run_gate.py)는 `fcl`, `fcl-eval`과 세계의 명령을 자식 프로세스로 부르고, [gate_judge.py](/home/jimmy/repos/full-continual-learning/experiments/p0/gate/gate_judge.py)가 남은 기록만 읽어 단계마다 PASS, FAIL, NOT RUN을 매긴다. 여정의 뜻은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §2.1에 있다.

## 리허설

저장소의 최상위 폴더에서 그대로 붙여 넣는다. 커밋하지 않은 파일이 있으면 시작 조건에서 멈춘다. 네트워크를 쓰지 않는다.

```bash
export OMP_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d)
.venv/bin/python -m tests.p0.tiny_model --out "$work/model" --seed 0 --world-names
FCL_RESULTS_DIR="$work/results" .venv/bin/python experiments/p0/gate/run_gate.py \
  --rehearsal --base local:fcl-tests/random-init-tiny --model-dir "$work/model"
echo "exit $?"
```

종료 코드가 0이고 `$work/results/gate_result.json`의 `status`가 PASS, `rehearsal`이 true, `full_scope`가 true, `counts_as_exit_gate`가 false여야 한다. `--reduced`를 더하면 관측 렌더링과 in, over2 칸만 돈다. 자동 시험이 쓰는 길이고 `full_scope`가 false로 찍힌다.

## 클라우드에서 돌리는 순서

인스턴스를 만들고 끝내는 일은 이 절차에 없다. 접속 정보는 원격 도구의 인자나 환경 변수로 준다(`python -m fcl.runtime.remote --help`). 아래의 `<…>`는 채울 자리다.

모델은 `HuggingFaceTB/SmolLM2-135M-Instruct`, revision은 `12fd25f77366fa6b3b4b768ec3050bf629380bac`이다. 받은 모델의 폴더는 원격의 `$HF_HOME/hub/models--HuggingFaceTB--SmolLM2-135M-Instruct/snapshots/<revision>`이다. `$HF_HOME`과 `$FCL_RESULTS_DIR`은 원격의 감싸개가 정하므로 명령을 `bash -c '…'`로 감싸 원격에서 풀리게 한다.

### 0. 준비

깨끗한 commit에서 부른다. 이 commit이 원격의 코드가 된다.

```bash
.venv/bin/python -m fcl.runtime.remote bootstrap --variant cpu \
  --model HuggingFaceTB/SmolLM2-135M-Instruct@12fd25f77366fa6b3b4b768ec3050bf629380bac
```

### 1. 첫 확인: 모델 파일

**실제 모델 폴더로 `fcl models check`가 성공한다(파일 hash의 고정 표와 같다).** 고정 표와 다르거나 파일이 모자라면 명령이 거부하고, 그러면 여기서 멈춘다. 표를 고쳐 맞추지 않는다.

```bash
.venv/bin/python -m fcl.runtime.remote run --run-id p0-models-check --expect models-check.json -- \
  bash -c 'fcl models check --base local:HuggingFaceTB/SmolLM2-135M-Instruct@12fd25f77366fa6b3b4b768ec3050bf629380bac --model-dir "$HF_HOME/hub/models--HuggingFaceTB--SmolLM2-135M-Instruct/snapshots/12fd25f77366fa6b3b4b768ec3050bf629380bac" --json > "$FCL_RESULTS_DIR/models-check.json"'
.venv/bin/python -m fcl.runtime.remote fetch --run-id p0-models-check --results-dir <받을 폴더>
```

### 2. 실제 tokenizer의 전수 검사

나와야 하는 값과 다음으로 가는 조건은 [README.md](/home/jimmy/repos/full-continual-learning/experiments/p0/preflight/README.md)(preflight)에 있다. 봉인 없이 돌리면 종료 코드가 4이므로 원격의 run은 OK로 닫히지 않고 `fetch`는 3으로 끝난다. `copy_ok`가 true이면 받은 것은 온전하다. `summary.json`의 `splits.not_run`이 `sealed-materials` 하나뿐이고 `merged.dev`에 NOT RUN이 없을 때만 다음으로 간다. dev 스물과 train 다섯을 만든다: 알려진 지름길의 문턱은 dev 세계를 스물 이상 합쳐야 판정한다.

```bash
.venv/bin/python -m fcl.runtime.remote run --run-id p0-preflight --expect preflight/summary.json -- \
  bash -c 'exec python experiments/p0/preflight/run_preflight.py --tokenizer "$HF_HOME/hub/models--HuggingFaceTB--SmolLM2-135M-Instruct/snapshots/12fd25f77366fa6b3b4b768ec3050bf629380bac" --dev 20 --train 5 --out "$FCL_RESULTS_DIR/preflight"'
.venv/bin/python -m fcl.runtime.remote fetch --run-id p0-preflight --results-dir <받을 폴더>
```

### 3. 종료 gate

`--rehearsal`을 주지 않는다. 결과 폴더는 `FCL_RESULTS_DIR`이 정하므로 `--out-dir`도 주지 않는다. 세계는 dev의 첫 seed로 만든다.

```bash
.venv/bin/python -m fcl.runtime.remote run --run-id p0-1-gate --expect gate_result.json -- \
  bash -c 'exec python experiments/p0/gate/run_gate.py --base local:HuggingFaceTB/SmolLM2-135M-Instruct@12fd25f77366fa6b3b4b768ec3050bf629380bac --model-dir "$HF_HOME/hub/models--HuggingFaceTB--SmolLM2-135M-Instruct/snapshots/12fd25f77366fa6b3b4b768ec3050bf629380bac"'
.venv/bin/python -m fcl.runtime.remote status --run-id p0-1-gate --tail 40
.venv/bin/python -m fcl.runtime.remote fetch --run-id p0-1-gate --results-dir <받을 폴더>
```

`status`에는 끝난 명령마다 한 줄이 보인다. `DONE`이 생긴 뒤에 받는다. 같은 run id는 다시 쓰지 못하므로 다시 돌릴 때는 다른 이름을 준다.

통과는 다음이 모두 맞을 때다.

- `fetch`가 0으로 끝났다.
- `gate_result.json`의 `status`가 PASS, `exit_code`가 0, `counts_as_exit_gate`가 true, `full_scope`가 true, `rehearsal`이 false다.
- `code.commit`이 준비에 쓴 commit이고 `code.source`가 bootstrap이다.
- 받은 폴더를 다시 판정해도(아래) 종료 코드가 0이고 `counts_as_exit_gate`가 true다.

### 4. 받은 폴더를 다시 판정하기

같은 commit의 저장소에서 부른다.

```bash
.venv/bin/python experiments/p0/gate/gate_judge.py <받은 결과 폴더>
```

결과 폴더의 기록만 읽어 모든 단계를 다시 매기고, 단계와 조건의 상태, `not_passed`, `counts_as_exit_gate`를 출력한다. 명령을 다시 돌리지 않으며 폴더에 아무것도 쓰지 않는다. 종료 코드의 뜻은 `run_gate.py`의 것과 같다. 저장된 판정은 믿지 않는다: `gate_result.json`에서 잇는 것은 도중에 난 예외의 목록인 `errors`뿐이고, 하나라도 있으면 FAIL이다. 그 파일이 없으면 기록만으로 판정하고 출력의 `note`에 그렇게 적는다. 폴더가 없거나 `plan.json`을 읽지 못하면 2로 거부한다. 계획에 `world_given`이 없는 앞의 판의 기록은 `commands-ended`가 FAIL이다. 단계와 조건의 상태까지만 저장된 것과 견준다: `regular-files`의 파일 수는 `gate_result.json`이 생긴 뒤라 하나 많다.

## 인자

| 인자 | 뜻 |
|---|---|
| `--base` | `local:<모델 id>@<revision>`. 꼭 준다. 예: `local:HuggingFaceTB/SmolLM2-135M-Instruct@12fd25f77366fa6b3b4b768ec3050bf629380bac`. 무작위 초기화 모델에는 revision이 없다 |
| `--model-dir` | 모델 파일이 있는 폴더. 꼭 준다 |
| `--tokenizer-dir` | `tokenizer.json`이 있는 폴더. 기본값은 모델 폴더 |
| `--world-dir` | 만들어 둔 dev 세계. 없으면 dev의 첫 seed로 만든다. 준 세계도 감사를 지나야 한다 |
| `--device`, `--dtype` | 기본값은 cpu와 float32 |
| `--out-dir` | 비었거나 없는 폴더. 기본값은 `FCL_RESULTS_DIR`. 둘 다 없으면 거부한다 |
| `--rehearsal` | 무작위 초기화 모델에만 쓴다. 고정 모델에 주거나, 무작위 초기화 모델에 주지 않으면 거부한다 |
| `--reduced` | 리허설에서만 받는다 |

줄이지 않은 실행의 범위는 arm 둘(base, ctx-full), 칸 셋(in, near, over2), 렌더링 둘(obs, doc)로 고정이고 인자로 줄일 수 없다.

| 종료 코드 | 뜻 |
|---|---|
| 0 | 모든 단계가 PASS |
| 1 | FAIL이 하나라도 있다 |
| 2 | 거부. 인자가 틀렸다(결과 파일 없음). 시작 조건이 FAIL인 것도 2이고, 이때는 결과 파일이 있으며 뒤의 단계는 돌지 않는다. 시작 조건을 매기다 예외가 난 것과, 시작 조건의 기록이 없는 것도 같다 |
| 4 | FAIL은 없지만 돌지 않은 단계가 있다 |

## 단계마다의 통과 조건

조건마다의 정확한 글과 근거(명령, run id, 값)는 `gate_result.json`의 `steps`에 있다. 하나라도 PASS가 아니면 그 단계는 PASS가 아니고, `not_passed`에 단계와 조건의 이름이 모인다. 조건을 매기지 못한 단계는 `condition`이 null인 한 줄로 든다.

| 단계 | 통과 조건 |
|---|---|
| 시작 | `fcl models check`가 성공한다. 고정 revision의 모델이다(리허설이면 무작위 초기화). 범위가 전체이거나 줄인 것이다. 코드가 커밋된 그대로이고 출처가 git이나 bootstrap이다. 세계를 만들었으면 seed를 정한 명령과 만든 명령이 0으로 끝났다. 세계가 dev이고, 감사가 0으로 끝났고, 감사한 뒤로 바뀌지 않았다 |
| ① | 능력, W, arm 설정의 hash, state digest가 보인다. 모든 run에 봉인된 모델과 코드가 시작 때 확인한 것과 같다. 세션의 세계를 자른 tokenizer가 모델의 것이다. hope/hope는 `ARM_NOT_AVAILABLE`, melete/mel-full은 `GROUP_NOT_AVAILABLE`로 거부되고 아무것도 생기지 않는다 |
| ② | 조각마다의 root ID, 순서, 시각이 넣은 차례로 남고 `stream_match`가 참이다 |
| ③ | 투입을 닫기 전의 과제가 거부된다. 칸마다 유효한 문항 전부에 답이 하나씩 있다(관측은 28, 47, 66). 직접 답한 것과 옮긴 것이 겹치지 않는다. `question_match`가 참이다. ctx-full의 over2는 모두 불가이고 호출이 0이며, 그 밖에는 불가가 없고 직접 답한 칸마다 호출이 있다 |
| ④ | run마다 장부의 줄이 OK이고 `ledger_match`가 참이며 INVALID 사유가 없다. 결과 상태는 NOT RUN, 등급은 0이다. run마다 온전히 닫혔다(아래). `evidence_eligible`이 참이고(리허설이면 거짓이고 막은 것이 가중치의 출처뿐이다. 참도 거짓도 아닌 값은 FAIL이다) 채점 파일이 지금의 그 run을 채점한 것이다. 보고서에 모든 run의 행이 칸마다 있고 상태와 등급이 채점의 것이며, 리허설의 표시는 리허설이면 모든 행에 있고 아니면 어디에도 없다. hash 사슬이 이어지고 줄마다 arm, 렌더링, 세 파일의 hash가 그 run의 것이다. `fcl ledger show`의 수가 장부를 더한 것이다 |
| ⑤ | arm과 렌더링마다 run이 하나씩 있고, 명령이 보인 이름표가 run에 봉인된 것과 같다. arm마다 설정이 하나이고 서로 다르며, 세계(결과 폴더의 것), 모델, 조각, 문항이 같다. 세계를 자른 tokenizer가 모델의 것이다 |
| ⑥ | 저장하고 중단한 뒤 남은 프로세스가 없다. 다른 기반의 재개가 REVISION_MISMATCH로 거부되고 run 폴더와 상태 폴더의 파일이 그대로다. run이 시작, 중단, 재개, 끝의 차례로 여닫혔고 이은 runtime의 프로세스 ID가 다르다. 다시 물은 여섯 문항에 불가가 없고 답과 출력 token id가 처음과 같다. 이은 run이 온전히 닫혔고, 채점 파일이 그 run의 것이고 `ledger_match`가 참이며, `fcl ledger show`의 수가 장부를 더한 것이다 |
| ⑦ | 철회 뒤의 state digest가 그 조각 없이 처음부터 넣은 다른 세션의 것과 같고, 그 세션의 run이 온전히 닫혔다. 철회 뒤에 모든 문항을 한 번씩 물었다. 그 문항들의 prompt hash가 그 세션의 것과 같고 철회 앞의 것과 다르다. 철회한 조각이 규칙으로 고른 것이고, 남은 조각의 root ID가 차례까지 그대로이며 그 세션에 넣은 것과 같다 |
| 재현 | 같은 설정의 run 둘(in 칸)이 서로 다른 폴더에서 온전히 닫혔고 모든 문항을 물었으며, 답, token id, 호출 수와 token이 같다. run마다 시작·재개와 끝·중단의 가중치 hash가 같다. 모델 폴더의 파일별 sha256이 전후에 같다 |
| 산출물 | 돌기로 한 명령 16개(세계를 받았으면 14개)가 모두 돌고 0으로 끝났으며 그 밖의 명령의 기록이 없다(`commands-ended`). 코드 폴더의 파일 목록과 코드 상태가 전후에 같다. 결과 폴더에 일반 파일만 있다. 명령마다 남은 프로세스가 없고, 남은 것을 끝낸 뒤에 다시 세어도 없다 |

- 온전히 닫힌 run은 `DONE`이 그 run의 것이고 OK이며, manifest, 이벤트, 장부, 예측 파일이 `DONE`의 목록에 있고, 폴더의 파일이 그 목록의 hash 그대로이고, 더 있는 것은 `DONE` 뒤에 생기는 `DONE`, `carried.jsonl`, `result.json`, `score_meta.json`, `score_comparisons.sha256`뿐인 run이다. ④의 묶음, ⑥의 세션, ⑦의 비교 세션, 재현의 run에 같은 검사를 쓴다.

- ⑦에서 답이 얼마나 바뀌었는지는 통과 조건이 아니다. 철회한 조각에 기대던 문항의 답 변화율과 나머지 문항의 유지율은 `values.retraction`에 값으로만 남는다. 모든 문항을 한 번씩 묻지 않았으면 두 비율은 null이고 `reason`에 까닭이 있다. 값을 구하다 예외가 났으면 `error`에 그 종류가 있다.
- ⑥과 ⑦의 run은 근거 자격을 요구하지 않는다. 철회 뒤에는 `stream_match`가 거짓인 것이 맞다.
- ⑦에서 철회할 조각은 규칙으로 고른다: 답 가능한 core 문항의 근거이고, 그 문장과 글이 다른 조각에 없고, 빼면 다른 조각이 그 세션의 첫 조각이 되는 것 가운데 가장 앞선 것이다. 그런 세션이 없으면 앞의 두 조건만 본다. 고른 것은 `plan.json`의 `session.retracted`에 있다.

## 실제 명령으로 돌지 않는 것

`gate_result.json`의 `limits`에도 적힌다. 단계의 상태에는 들지 않는다.

- 명령 사이에 runtime을 살려 두는 길(FIFO)은 원격 감싸개 아래에서 돌지 않는다. 그래서 실제 가중치로는 NOT RUN이고, host의 무작위 초기화 모델 시험([test_cli_journey.py](/home/jimmy/repos/full-continual-learning/tests/p0/test_cli_journey.py))만 있다. 이 스크립트는 `fcl script`와 `fcl eval`만 쓴다.
- 복원이 저장본의 revision과 가중치 hash를 견주어 거부하는 검사(REVISION_MISMATCH, V0-21)는 실제 명령으로 닿을 수 없다. 다른 기반을 준 `session resume`은 runtime을 띄우기 전에 명령이 거부한다. 그 검사는 runtime의 시험([test_runtime_store.py](/home/jimmy/repos/full-continual-learning/tests/p0/test_runtime_store.py), [test_runtime_resume.py](/home/jimmy/repos/full-continual-learning/tests/p0/test_runtime_resume.py))에만 있고 실제 명령으로는 NOT RUN이다.
- 원격 감싸개를 지난 실행은 host의 리허설에 없다. 리허설은 결과 폴더를 `FCL_RESULTS_DIR`로 주는 조건만 같다.
- 남은 프로세스는 환경의 표지로 찾는다. 표지를 지웠거나 `/proc`에서 읽히지 않는 프로세스는 세지 못한다. 명령에는 시간 한도가 없어서, 끝나지 않는 명령은 스크립트도 끝나지 않게 한다. 인스턴스의 자동 종료를 따로 걸어 둔다.

## 이 판정이 잡지 못하는 것

- ⑦은 철회한 상태를, 그 조각만 뺀 세계를 처음부터 넣은 세션과 견준다. 제품의 철회와 비교 세계를 쓰는 코드가 같은 잘못을 하면 두 쪽이 함께 틀려 ⑦이 잡지 못한다.
- 답이 맞는지는 보지 않는다. 모든 문항에 같은 답을 내는 모델도 지날 수 있다.

## 받을 파일

`fetch`는 결과 폴더 전체를 받는다. 받은 뒤에 이것들이 있는지 본다.

- `gate_result.json`, `plan.json`, `after.json`
- `commands/`: 명령마다의 인자, 종료 코드, 출력
- `scripts/`: `fcl script`에 준 명령의 줄
- `world/`, `audit.json`: 세계와 감사
- `batch/`: run 넷, `ledger.tsv`, `eval-<hash>.report/`
- `session/runs/`, `session/state/`: ⑥과 ⑦의 run 둘
- `without/`, `without-questions.gen.jsonl`: 철회할 조각만 없는 비교 세계와 그 질문
- `repeat-1/`, `repeat-2/`: 재현의 run

**`scripts/`의 줄에는 그것이 돈 자리의 절대 경로가 그대로 들어 있다.** 공개 문서에 옮기지 않는다. `commands/`의 인자와 출력에서는 그 자리가 가려져 있다.

## 실패했을 때

1. 인스턴스를 끝내기 전에 `fetch`로 받는다. 실패한 run도 `DONE`이 있으면 받아지고, 종료 코드 3은 사본이 온전하다는 뜻이다.
2. `status --tail 200`의 출력을 함께 남긴다. 감싸개의 `log.txt`는 결과 폴더에 들지 않는다.
3. `gate_result.json`의 `not_passed`와 `errors`를 읽고, 그 조건의 근거에 적힌 명령의 `commands/<이름>.json`과 run 폴더를 본다.
4. 받은 폴더를 고치지 않고 보관한다. 같은 폴더에 다시 돌리지 않는다: 결과 폴더가 비어 있지 않으면 스크립트가 거부한다.
5. 조건을 고쳐 통과시키지 않는다. 원인을 고친 commit으로 처음부터 다시 돈다.

# SPK-1 첫 부분을 GPU 인스턴스에서 돌리는 순서

이 문서는 SPK-1 사전 등록의 첫 부분을 실행하는 순서다. 등록 문서가 정본이고 이 문서와 어긋나면 등록 문서를 따른다: [README.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/README.md), [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md), [toy_world_spec.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/toy_world_spec.md), [n2_first_measurement.md](/home/jimmy/repos/full-continual-learning/experiments/p1/n2_first_measurement.md).

## 범위

- 돌리는 것: 첫 부분이다. 두 기반(`s135`, `s360`), 판정 세계 2000 ~ 2002, 쓰기 step 1·3·10, 학습 없는 쓰기.
- 이 코드가 돌리지 않는 것: 예비 성공의 되풀이(dev 세계 반복 등)와 2단계 이후.
- **첫 부분의 결과는 SPK-1 전체를 말하지 않는다.** 결과 파일의 「SPK-1 전체」는 NOT RUN이고 표 D도 NOT RUN이다.
- 세계 만들기 (b)와 일반 글 파일 (c)는 감독 세션의 일이고, (d)의 보정보다 먼저 끝낸다. 그러니 판정 세계를 모델에 처음 묻는 (f)보다도 먼저다.
- 보정, 판정, 이어 돌기는 모두 같은 GPU 상품과 같은 이미지에서 돈다. 보정 설정(`settings-calibration.json`)이 그때의 라이브러리 판본(`libraries`)과 GPU 이름(`gpu`)을 고정하고 판정 설정이 그것을 물려받는다. 하나라도 다르면 실행기가 모델에 묻기 전에 거부한다(종료 코드 2). 이미지 자체를 견주는 도구는 없다.
- 시간과 금액: 첫 실측 뒤 채운다. 이 문서에는 적지 않는다.

## 표기

- `<results>`는 저장소 밖의 결과 폴더다. 인스턴스 하나에 하나를 쓴다. 원격 러너가 `<results>/<run id>/`에 run의 사본을 둔다. 결과 파일은 그 안의 `results/`에 있다.
- run id는 영문, 숫자, `_`, `-`다. 같은 인스턴스에서 같은 run id를 다시 쓸 수 없다.
- `<s135-model>`, `<s360-model>`은 인스턴스의 코드 폴더에서 본 모델 snapshot의 상대 경로다. 원격 run의 현재 폴더는 코드 폴더이고 `prepare`가 받은 모델은 다음 자리에 있다.
  - `<s135-model>` = `../../hf/hub/models--HuggingFaceTB--SmolLM2-135M-Instruct/snapshots/12fd25f77366fa6b3b4b768ec3050bf629380bac`
  - `<s360-model>` = `../../hf/hub/models--HuggingFaceTB--SmolLM2-360M-Instruct/snapshots/a10cc1512eabd3dde888204e902eca88bddb4951`
- 인스턴스의 앞 run의 결과는 `../../runs/<run id>/results`다.
- 원격 명령의 접속 정보는 환경 변수(`FCL_REMOTE_HOST`, `FCL_REMOTE_PORT`, `FCL_REMOTE_USER`, `FCL_REMOTE_KEY_FILE`, `FCL_REMOTE_KNOWN_HOSTS`, 선택 `FCL_REMOTE_DIR`)로만 준다. 값은 저장소에 적지 않는다.
- host의 명령은 저장소 root에서 부른다.

인스턴스를 만들고 끝내는 것은 감독 세션이 한다. 이 저장소의 명령에는 만들거나 끝내는 것이 없다. `<run id>.collected` 표지를 사람이 본 뒤에 끝낸다.

## 원격 run 하나를 다루는 법

아래 단계의 `launch` 한 번마다 같은 방식으로 지켜보고 거둔다.

```bash
.venv/bin/python -m experiments.p1.remote watch --run-id <run-id> --results-dir <results> --interval-s 60
.venv/bin/python -m experiments.p1.remote collect --run-id <run-id> --results-dir <results>
```

- `watch`가 종료 코드 4(최대 시간)로 끝나도 원격 작업은 계속 돈다. 같은 run id로 `watch`를 다시 부른다.
- 종료 코드 3은 사본은 받았지만 run이 OK가 아니라는 뜻이고, 5는 run이 lost, invalid, missing이라는 뜻이다. 까닭을 `<results>/<run id>/log.txt`(받지 못했으면 `<results>/.partial/<run id>/log.txt`)에서 본다.
- 끝났다고 확인되지 않은 run이 인스턴스에 있으면 `prepare`와 `launch`(`all`의 launch 단계 포함)가 거부한다. 그 run을 먼저 거둔다.
- `launch`(또는 `all`의 launch 단계)가 0이 아닌 코드로 끝났으면 원격 작업이 이미 떴을 수 있다. 다른 run id로 다시 띄우지 말고 같은 run id로 `watch`를 부른다. `watch`가 5로 끝나고 상태가 missing이면 그 run은 뜨지 않은 것이다.
- 결과 폴더(`<results>`) 하나에 `remote` 명령은 한 번에 하나만 돌린다. `watch`가 도는 동안 `collect`를 따로 부르지 않는다.
- 거둔 뒤 `<results>/session.json`의 `runs`에서 그 run id의 `code_commit`이 보낸 commit(`prepare`를 부른 때의 `git rev-parse HEAD`)과 같은지 본다. 다르면 그 run을 근거로 쓰지 않는다. run은 마지막 `prepare`가 보낸 코드로 돈다.
- 명령이 죽은 run은 같은 run id로 다시 띄울 수 없다. 새 run id로 띄우고, shard를 도는 run(보정, 판정)은 `--resume-run <앞 run id>`를 더해 끝난 shard를 이어받는다.

## 시작 전: host 리허설(근거 아님)

돈을 쓰기 전에 같은 명령이 끝까지 도는지 host에서 본다. 무작위 초기화 소형 모델을 쓰므로 결과는 `리허설(근거 아님)`이고 판정의 근거가 아니다. 실제 가중치를 받지 않는다. [rehearse.py](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/rehearse.py)가 `toy_world generate`, `runner settings·calibrate·plan·judge`, `judge score·judge`를 차례로 부르고 저장한 출력을 대조한다.

```bash
.venv/bin/python -m experiments.p1.spk1.rehearse --out <results>/rehearsal
.venv/bin/python -m experiments.p1.n2 --rehearsal --base-dir tiny=<results>/rehearsal/tiny --out <results>/n2-rehearsal
```

- 통과하면 종료 코드 0이고 `<results>/rehearsal/rehearsal.json`의 `problems`가 비어 있다.
- 유료 실행에 쓸 커밋에서 돌린다. (c)의 커밋은 `experiments/p1/spk1/` 아래에 `.py`를 더해 코드 경로의 내용 hash를 바꾸므로, 그 커밋 뒤에 새 `--out` 폴더로 다시 돌린다. `rehearsal.json`의 `code_sha256`이 (d)의 보정 설정(`settings-calibration.json`)의 `code_sha256`과 같은지 본다. 다르면 그 리허설은 유료 실행의 코드를 본 것이 아니다.
- 끊기면 같은 명령을 다시 부른다. 끝난 것은 건너뛰고 run은 `--resume-run`으로 잇는다. 덜 끝난 것은 `.aborted-<n>`으로 옮긴다.

## (a) 첫 실측

- 입력: 커밋된 깨끗한 작업 트리, 새 인스턴스, 접속 환경 변수.
- 하는 일: `probe`(설치 전 환경 읽기), `prepare`(코드 동기화, 환경 설치, 두 모델 받기), 실측 run, 지켜보기, 거두기.
- 모델 호출 수: [n2_first_measurement.md](/home/jimmy/repos/full-continual-learning/experiments/p1/n2_first_measurement.md)의 항목대로다. 판정 세계를 묻지 않는다.
- 출력: `<results>/session.json`, `<results>/<n2-id>/results/`의 `n2.json`, `tables.md`, `items/`, `logs/`.

```bash
.venv/bin/python -m experiments.p1.remote all --run-id <n2-id> --results-dir <results> --requested-at <requested-at> --reachable-at <reachable-at> --expect n2.json -- python -m experiments.p1.n2 --gpu-class <24|48>
.venv/bin/python -m experiments.p1.n2 tables --result <results>/<n2-id>/results/n2.json --session <results>/session.json --out <results>/n2-tables.md
.venv/bin/python -m experiments.p1.spk1.runner plan --measurement <results>/<n2-id>/results/n2.json
```

- `--requested-at`은 인스턴스 만들기를 청한 때, `--reachable-at`은 접속이 된 때다. 시간대가 있는 ISO 8601 시각으로 둘을 함께 준다. 하나라도 주지 않으면 첫 실측 문서 4절의 「만들기 요청 → 접속 가능」이 빈다.
- `--accept-new-host-key`는 known_hosts에 그 host의 key가 없을 때의 첫 접속에만 준다.
- `--gpu-class 48`은 24GB 급의 결과 파일이 있어야 한다. `--previous <24GB 급의 n2.json>`을 더한다. 없으면 모델을 올리기 전에 거부된다. 경로는 인스턴스의 코드 폴더에서 본 것이다. 커밋하지 않은 파일을 인스턴스에 보내는 명령은 이 저장소에 없으므로 코드 폴더 밖에 먼저 옮겨 둔다.
- 끊겼을 때: `watch`, `collect`를 다시 부른다. run이 죽었으면 새 run id로 다시 띄운다(그 run은 처음부터 잰다). `prepare`가 남긴 `prepare.lock`은 파일에 적힌 PID의 프로세스가 없을 때만 지운다.
  - 끊긴 `prepare` 뒤에는 `probe`로 접속을 확인한 뒤 `prepare`를 다시 부른다. 로컬에서 끊어도 인스턴스 쪽 단계(설치, 받기)는 더 돌 수 있다. `probe`는 그 단계가 남아 있는지를 말하지 않고, 겹친 준비는 서로를 막지 않는다.
- 사람이 하는 일:
  - 첫 run에서 `nvidia-smi`의 compute 앱 목록에 실측 프로세스가 보이는지 확인한다. 보이지 않으면 GPU 메모리 칸은 근거가 아니다.
  - 인스턴스 이미지에 `HF_HUB_CACHE`가 미리 잡혀 있으면 모델이 `<s135-model>` 자리 밖에 받아져 `prepare`의 모델 확인이 실패한다. 그러면 진행하지 않는다.
  - `n2.json`의 `counts_as_evidence`를 보고, `plan --measurement`의 어림과 M5의 처리량으로 `--procs`, `--threads`, 단계 1의 시간과 금액 상한을 정한다(README.md 8절).

## (b) 실제 tokenizer로 세계를 만든다

- 입력: `toy_world_spec.md`, 고정 revision의 두 tokenizer(`prepare`가 받은 snapshot의 `tokenizer.json`), seed 1000(보정)과 2000 ~ 2002(판정).
- 모델 호출: 없다. 가중치를 올리지 않는다.
- 출력: `<results>/<world-id>/results/worlds/<세계 id>/`에 `pieces.jsonl`, `questions.jsonl`, `oracle.jsonl`, `world.json`, `plan.json`, `checks.json`. 표준 출력에 세계마다 sha256과 `piece_tokens`.

```bash
.venv/bin/python -m experiments.p1.remote launch --run-id <world-id> --results-dir <results> --expect worlds/toy1-main-2002/checks.json -- bash -c 'python -m experiments.p1.spk1.toy_world generate --split cal --seeds 1000 --tokenizer s135=<s135-model> --tokenizer s360=<s360-model> --out "$FCL_RESULTS_DIR" && python -m experiments.p1.spk1.toy_world generate --split main --seeds 2000 2001 2002 --tokenizer s135=<s135-model> --tokenizer s360=<s360-model> --out "$FCL_RESULTS_DIR"'
.venv/bin/python -m experiments.p1.spk1.toy_world check --world <results>/<world-id>/results/worlds/toy1-main-2000
```

- 끊겼을 때: 새 run id로 다시 만든다. 결정적이라 sha256이 같아야 한다.
- 사람이 하는 일: 종료 코드가 0인지 본다. **조각이 320 token을 넘으면 멈추고** 명세(`toy_world_spec.md`)를 고쳐 커밋한 뒤 세계를 새로 만든다. 점검 기준을 고치지 않는다. 판정 세계를 모델에 한 번이라도 물은 뒤에는 명세를 고치지 않는다.

## (c) 일반 글 파일과 sha256

- 입력: README.md 7절 「일반 글」의 두 책의 고정 commit.
- 하는 일(감독 세션): 책마다 16구간, 합 32구간의 파일을 만든다. JSONL이고 줄 하나가 `window`, `title`, `repository`, `commit`, `text`를 가진다(형식은 `experiments/p1/spk1/runner/general_text.py`). 구간마다 두 tokenizer 모두에서 256 token 이상이어야 한다. 고르는 규칙, 만드는 스크립트, 만든 파일, sha256을 `experiments/p1/spk1/general_text/`에 커밋한다. **만드는 스크립트는 저장소에 아직 없다.**
- 모델 호출: 없다.
- 출력: `experiments/p1/spk1/general_text/`에 커밋한 것. 고르는 규칙, 만드는 스크립트, JSONL 파일, 그 파일의 sha256이다.

```bash
sha256sum experiments/p1/spk1/general_text/<general-text-file>
```

- 끊겼을 때: 이어 만드는 도구는 없다. 파일을 처음부터 다시 만들고 sha256을 다시 적는다. (d)의 보정 설정을 만든 뒤에는 파일을 바꾸지 않는다(보정 때의 일반 글과 다르면 (e)의 설정 도구가 거부한다).
- 순서: 코드 경로의 내용 hash가 `experiments/p1/spk1/`의 `.py`를 포함하므로, (c)의 커밋은 (d)보다 먼저다.

## (d) 보정과 관문

- 입력: (b)의 세계, (c)의 파일, 커밋된 깨끗한 트리.
- 하는 일: 인스턴스를 (c)의 커밋으로 다시 맞춘 뒤 보정 설정을 만들고 보정 run을 돈다. 판정 세계를 묻지 않는다.
- 호출 수: `plan`의 `calibration`에 적힌 수다(기반이 둘이고 η가 7개면 쓰기 1,960 step, 생성 9,200, 일반 글 forward 5,376, 9개면 2,520 step, 11,600, 6,912). 빈 가지의 일반 글 forward(기반마다 32)와 함수 보존 점검은 따로다. 좁히기로 돈 η만큼 는다.
- 출력: `<results>/<cal-settings-id>/results/settings-calibration.json`, `<results>/<cal-id>/results/`에 shard 폴더, `calibration.json`, `stage.json`.

```bash
.venv/bin/python -m experiments.p1.remote prepare --run-id <prepare-id> --results-dir <results> --repo .
.venv/bin/python -m experiments.p1.remote launch --run-id <cal-settings-id> --results-dir <results> --expect settings-calibration.json -- python -m experiments.p1.spk1.runner settings --phase calibration --worlds-dir ../../runs/<world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --base-dir s135=<s135-model> --base-dir s360=<s360-model>
.venv/bin/python -m experiments.p1.remote launch --run-id <cal-id> --results-dir <results> --expect calibration.json -- python -m experiments.p1.spk1.runner calibrate --settings ../../runs/<cal-settings-id>/results/settings-calibration.json --worlds-dir ../../runs/<world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --base-dir s135=<s135-model> --base-dir s360=<s360-model> --procs <p> --threads <t>
```

- 끊겼을 때: 같은 인스턴스면 새 run id로 띄우면서 `--resume-run <앞 cal-id>`를 더한다.
- 인스턴스가 바뀌었을 때: 보정은 인스턴스를 바꿔 이을 수 없다(`plan --remaining-from`은 판정 shard만 낸다). 새 인스턴스에서 보정 설정(`settings --phase calibration`)부터 다시 한다. (b)의 세계도 그 인스턴스에 다시 만든다(sha256이 같아야 한다).
- 사람이 하는 일: `stage.json`의 `stopped_at_gate`를 본다. 관문에 걸린 기반은 판정 설정에서 「보정 단계에서 걸림」이 되고 그 기반의 판정 세계는 돌리지 않는다. 두 기반이 모두 걸리면 판정 설정을 만들 수 없다. 관문과 η 고르기의 규칙(criteria.md 4절)은 고치지 않는다.

## (e) 실행 설정을 커밋한다

**판정 코드의 독립 검토가 끝난 것을 확인한 뒤에** 한다. 판정 세계는 이 단계 전에 모델에 묻지 않는다.

- 입력: (d)의 설정과 보정 결과, (b)의 세계, (c)의 파일.
- 정하는 것: 보조 생성의 묶음 크기. 첫 실측의 묶음 1 처리량이 예산에 맞으면 `1`, 아니면 `8`이다. `8`이면 보조 생성에서 나온 칸에 「직렬과의 동등성 미확인」이 붙는다. 본 판정 생성은 언제나 1이다.
- 설정에 들어가는 것: η, 등록 문서의 sha256, 코드 경로의 내용 hash, 세계와 일반 글의 hash. 값은 도구가 적고 사람이 손으로 고치지 않는다. 칸의 목록은 [settings.template.json](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/settings.template.json)에 있다(그 파일 자체는 거부된다).
- 모델 호출: 없다. host에서 만든다.
- 출력: `<results>/settings-judgement/`의 `settings-judgement.json`, `calibration.json`. 두 파일의 사본을 `experiments/p1/spk1/settings/`에 커밋한다. 마지막 `prepare`는 그 커밋을 인스턴스에 보낸다.

```bash
.venv/bin/python -m experiments.p1.spk1.runner settings --phase judgement --settings <results>/<cal-settings-id>/results/settings-calibration.json --calibration <results>/<cal-id>/results/calibration.json --worlds-dir <results>/<world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --world-seeds 2000 2001 2002 --aux-batch <1|8> --out <results>/settings-judgement
mkdir -p experiments/p1/spk1/settings
cp <results>/settings-judgement/settings-judgement.json <results>/settings-judgement/calibration.json experiments/p1/spk1/settings/
git add experiments/p1/spk1/settings
git commit -m "SPK-1 첫 부분의 판정 실행 설정" -- experiments/p1/spk1/settings
.venv/bin/python -m experiments.p1.remote prepare --run-id <prepare-judge-id> --results-dir <results> --repo .
```

설정 파일은 `.json`이라 코드 경로의 내용 hash가 바뀌지 않는다. 설정과 보정 결과를 커밋한 뒤 새 HEAD로 `prepare`를 다시 불러 원격 코드가 그 커밋과 같게 한다.

- 끊겼을 때: 설정 도구는 이미 있는 파일을 덮어쓰지 않는다. `--out` 폴더에 `settings-judgement.json`이 있으면 `FileExistsError`(종료 코드 2)로 끝난다. 지우지 말고 새 폴더(`<results>/settings-judgement-2`)를 `--out`에 주고 그 폴더의 두 파일을 복사한다. 복사 뒤에 끊겼으면 `git status`로 커밋됐는지 보고 커밋한다. `prepare`가 끊겼으면 새 run id로 다시 부른다(남은 `prepare.lock`은 (a)와 같이 다룬다).

## (f) 판정 실행

- 입력: (e)의 커밋된 설정, (b)의 세계, (c)의 파일.
- 호출 수(두 기반이 모두 도는 경우): shard 26, 쓰기 7,392 step, 생성(답하는 질문) 112,800, 일반 글 forward 9,280. 표 밖: 함수 보존 점검 52, 복원 검사 2,016, 조각의 재현 720. 기반 하나면 shard 13, 3,696 step, 56,400, 4,640. 텐서를 저장하는 가지는 기반마다 504개다.
- run id는 보정과 다른 것을 쓴다.
- 출력: `<results>/<judge-id>/results/`에 shard 폴더, `stage.json`, `judge/result.json`, `judge/tables.md`.

```bash
.venv/bin/python -m experiments.p1.spk1.runner plan --settings experiments/p1/spk1/settings/settings-judgement.json
.venv/bin/python -m experiments.p1.remote launch --run-id <judge-id> --results-dir <results> --expect judge/result.json -- python -m experiments.p1.spk1.runner judge --settings experiments/p1/spk1/settings/settings-judgement.json --worlds-dir ../../runs/<world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --base-dir s135=<s135-model> --base-dir s360=<s360-model> --procs <p> --threads <t>
```

- 두 기반의 `--base-dir`를 모두 준다. 보정에서 걸려 돌지 않는 기반의 것도 준다. 채점이 설정의 모든 기반의 모델 폴더를 견주기 때문이다. 받지 않은 기반이 있으면 shard는 돌지만 채점하지 않고 까닭을 `stage.json`의 `note`에 적는다. 그때는 (g)의 명령으로 채점한다.
- 예산 때문에 빼야 하면 README.md 8절의 순서(누적 판독의 틀린 조각, 같은 표면, 누적 판독)에서 앞의 몇 개를 띄우기 전에 `--skip-optional <1|2|3>`으로 정한다. 뺀 것은 결과에 적힌다. 끊긴 뒤에 이어 돌 때도 같은 값을 준다.
- 끊겼을 때(같은 인스턴스): 새 run id로 `--resume-run <앞 judge-id>`를 더해 띄운다. 끝난 shard는 복사하고 덜 끝난 것은 다시 돈다.
- 인스턴스가 바뀌었을 때: 끝난 shard 폴더를 옮기지 않는다. 거둔 run 폴더에서 남은 shard를 뽑는다.

```bash
.venv/bin/python -m experiments.p1.spk1.runner plan --settings experiments/p1/spk1/settings/settings-judgement.json --remaining-from <results>/<judge-id>/results
```

  이어 띄운 run이 있으면 (g)의 「주는 run 폴더」대로 고른다. 거두지 못했으면 `<results>/.partial/<judge-id>/results`를 준다(끝난 shard만 센다). 새 인스턴스에는 새 결과 폴더(`<results-2>`)를 쓴다. 같은 커밋으로 `prepare`를 부르고 (b)의 세계를 다시 만든 뒤(sha256이 같아야 한다), `plan`이 낸 shard id만 `--shards <id> <id> ...`로 새 run id에 돈다. 이 run은 `--expect judge/result.json`을 주지 않는다. 다 모이지 않은 run은 채점하지 않는다. GPU 종류와 라이브러리 판본이 설정과 같아야 한다.

- 사람이 하는 일: `stage.json`의 `failed`, `remaining`, `scored`를 본다. `failed`가 있으면 까닭을 보고 멈춘다. 결과를 보고 설정이나 η를 고치지 않는다.

## (g) 거둔 폴더로 다시 채점하고 판정한다

- 입력: 아래 규칙으로 고른 run 폴더의 `results`, (b)의 세계, (c)의 파일, (e)의 설정과 보정 결과. host의 작업 트리는 설정의 코드 내용 hash와 같은 코드여야 한다.
- 주는 run 폴더: 같은 shard가 두 폴더에서 끝나 있으면 `ShardError: ... is finished twice, not choosing`(종료 코드 2)로 멈춘다. 거둔 폴더를 모두 주지 않는다.
  - 한 인스턴스에서 `--resume-run`으로 이은 run들은 그 가운데 **마지막 run 하나**만 준다. 이어 띄울 때 앞 run의 끝난 shard가 그 폴더에 복사된다.
  - 이어 띄운 run의 `log.txt`에 `"copied"` 줄이 없으면 복사를 마치기 전에 멈춘 것이라 shard를 돌지 않았다. 채점에도 다음 `--resume-run`에도 그 run 대신 바로 앞 run을 준다.
  - 다른 인스턴스에서 돈 run(`--shards`)은 함께 준다. 그 인스턴스에서도 이어 띄웠으면 마찬가지로 마지막 run 하나다.
  - (f)의 `plan --remaining-from`에도 같은 규칙을 쓰고, 그때 준 폴더를 여기에도 준다.
- 모델 폴더: `<s135-folder>`, `<s360-folder>`는 이 명령을 부르는 곳에 있는 두 기반의 모델 snapshot 폴더다. 파일의 sha256을 설정과 견주기만 하고 올리지 않는다. 보정에서 걸린 기반의 것도 준다. 하나라도 주지 않으면 `judge`는 판정하지 않는다(종료 코드 2). host에 두 폴더가 없으면 인스턴스를 끝내기 전에 그 인스턴스에서 원격 run으로 `judge`를 부른다. 그때 모델 폴더는 `<s135-model>`과 `<s360-model>`, 세계와 run 폴더는 `../../runs/<run id>/results`의 것이고 `--out`은 그 run의 결과 폴더 안이다.
- 모델 호출: 없다.
- 출력: `<results>/scores.jsonl`, `<results>/rejudge/`의 `result.json`, `tables.md`. 배선 검사는 파일을 쓰지 않고 표준 출력에 JSON 한 줄을 낸다.

```bash
.venv/bin/python -m experiments.p1.spk1.judge score --worlds-dir <results>/<world-id>/results/worlds --out <results>/scores.jsonl <results>/<judge-id>/results
.venv/bin/python -m experiments.p1.spk1.judge judge --settings experiments/p1/spk1/settings/settings-judgement.json --worlds-dir <results>/<world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --calibration experiments/p1/spk1/settings/calibration.json --weights s135=<s135-folder> --weights s360=<s360-folder> --out <results>/rejudge <results>/<judge-id>/results
cmp <results>/<judge-id>/results/judge/tables.md <results>/rejudge/tables.md
diff <results>/<judge-id>/results/judge/result.json <results>/rejudge/result.json
.venv/bin/python -m experiments.p1.spk1.rehearse --wiring <results>/<judge-id>/results --worlds-dir <results>/<world-id>/results/worlds
```

- 배선 검사: 마지막 명령(`rehearse --wiring`)은 답 행의 가지가 그 조건의 가지인지, 그 가지에 쓴 조각이 맞는지를 본다. 리허설의 끝에서 하는 검사와 같다. 채점에 준 run 폴더를 그대로 준다(여럿이면 나란히). 종료 코드가 0이 아니면 결과를 쓰지 않는다. 0이어도 `shards_not_checked`(끝나지 않아 보지 않은 shard)가 비어 있는지 본다. `rows_without_branch_record`는 가지의 기록이 없어 쓴 조각을 대조하지 못한 행의 수이고, 발산해 만들지 않은 가지의 행이 여기에 든다.
- 끊겼을 때: 채점 도구는 이미 있는 파일을 덮어쓰지 않는다. `score`의 `--out` 파일이 있거나 `judge`의 `--out` 폴더에 `result.json`이 있으면 `FileExistsError`(종료 코드 2)로 끝난다. 지우지 말고 새 이름(`<results>/scores-2.jsonl`, `<results>/rejudge-2`)을 `--out`에 준다.
- 인스턴스가 바뀌어 폴더가 여럿이면 `results` 폴더(`<results>/<judge-id>/results <results-2>/<judge-id-2>/results`)를 끝에 나란히 준다. 그때는 인스턴스의 판정이 없으므로 다른 `--out`으로 두 번 판정해 견준다.
- 사람이 하는 일: `tables.md`와 `result.json`이 모두 같아야 한다. 다른 값이 있으면 결과를 쓰지 않는다. 배선 검사의 종료 코드와 출력을 본다.

## (h) 보고

- 입력: (f)의 `judge/`나 (g)의 `<results>/rejudge/`에 있는 `tables.md`와 `result.json`, (g)의 `scores.jsonl`과 배선 검사의 출력, run id, 실행 설정. 인스턴스가 바뀌어 `judge/`가 없으면 아래 명령의 두 경로를 `<results>/rejudge/`의 것으로 바꾼다. (g)에서 새 이름을 썼으면 그 이름을 쓴다.
- 출력: 보고 글, 증거 파일의 sha256 목록, 요약 표. 큰 파일과 세계는 저장소 밖에 둔다. 저장소에는 sha256 목록과 요약 표만 둔다.
- 모델 호출 수: 없다.
- 끊겼을 때: 없다. `sha256sum`은 읽기만 하므로 다시 부른다.
- 사람이 하는 일:
  - `tables.md`와 `result.json`, run id, 실행 설정의 sha256, 증거 파일의 sha256 목록을 보고한다.
  - 표 A의 판정, 관문에 걸린 조건, 뺀 생성, `aux-batch`의 표시, 재현 수준(README.md 6.4절)을 함께 적는다. 「SPK-1 전체」와 표 D는 NOT RUN이다.
  - 배선 검사(`rehearse --wiring`)의 결과를 적는다: 조건마다 본 행의 수(`checked_rows`)와 어긋난 행의 수(`misrouted`). 0이 아닌 `rows_without_branch_record`와 `shards_not_checked`도 적는다.
  - 첫 부분만으로 SPK-1 전체를 말하지 않는다.

```bash
sha256sum <results>/<judge-id>/results/judge/result.json <results>/<judge-id>/results/judge/tables.md <results>/scores.jsonl
```

## 사람이 하는 일과 도구가 하는 일

| 단계 | 사람(감독 세션) | 도구 |
|---|---|---|
| 리허설 | 부르고 `rehearsal.json`을 본다 | 명령 실행과 대조 |
| (a) | 인스턴스 만들고 접속 정보 주기, 메모리·GPU 확인, 예산 정하기 | 환경 설치, 모델 받기, 실측, 표 |
| (b) | 종료 코드와 `piece_tokens` 보기, 넘으면 명세 고치기 | 세계 만들기와 점검 |
| (c) | 파일과 스크립트 만들고 커밋 | 형식과 길이 검사(실행 때) |
| (d) | `stopped_at_gate` 보기 | 관문과 η 고르기 |
| (e) | 검토 확인, 묶음 크기 정하기, 커밋 | 설정 만들기 |
| (f) | 지켜보기, 끊기면 잇기 | 실행, 판정 |
| (g) | 값 견주기, 배선 검사의 종료 코드와 출력 보기 | 채점, 판정, 배선 검사 |
| (h) | 보고, 인스턴스 끝내기 | 표 |

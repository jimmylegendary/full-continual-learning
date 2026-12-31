# SPK-1 첫 부분과 단계 1의 되풀이를 GPU 인스턴스에서 돌리는 순서

이 문서는 SPK-1 사전 등록의 첫 부분과 단계 1의 되풀이를 실행하는 순서다. 등록 문서가 정본이고 이 문서와 어긋나면 등록 문서를 따른다: [README.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/README.md), [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md), [toy_world_spec.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/toy_world_spec.md), [n2_first_measurement.md](/home/jimmy/repos/full-continual-learning/experiments/p1/n2_first_measurement.md).

## 범위

- 돌리는 것: 첫 부분(두 기반 `s135`·`s360`, 판정 세계 2000 ~ 2002, 쓰기 step 1·3·10, 학습 없는 쓰기)과 그 예비 성공 칸의 단계 1 되풀이(되풀이 세계 2003 ~ 2005, (j))다.
- 이 코드가 돌리지 않는 것: 진단 실행(증강 (나)), dev 세계의 반복, 단계 2 이후와 그 되풀이.
- **첫 부분의 결과는 SPK-1 전체를 말하지 않는다.** 판정 명령의 결과 파일에서 「SPK-1 전체」는 언제나 NOT RUN이다. 첫 부분의 결과 파일은 표 D도 NOT RUN이고, 되풀이의 결과 파일은 표 D를 채운다. 전체 판정은 (i)의 명령이 낸다.
- 되풀이의 라이브러리 판본과 GPU는 되풀이 설정을 만든 기계의 것이다. 판정의 것과 견주지 않고 함께 적는다.
- 세계 만들기 (b)와 커밋된 일반 글 파일의 확인 (c)는 감독 세션의 일이고, (d)의 보정보다 먼저 끝낸다. 그러니 판정 세계를 모델에 처음 묻는 (f)보다도 먼저다. 일반 글 파일과 그것을 만드는 스크립트는 판정 코드와 같은 commit에 이미 있다.
- 보정, 판정, 이어 돌기는 모두 같은 GPU 상품과 같은 이미지에서 돈다. 보정 설정(`settings-calibration.json`)이 그때의 라이브러리 판본(`libraries`)과 GPU 이름(`gpu`)을 고정하고 판정 설정이 그것을 물려받는다. 하나라도 다르면 실행기가 모델에 묻기 전에 거부한다(종료 코드 2). 설정과 견주는 라이브러리는 python, torch, transformers, safetensors의 넷이다. 그 밖의 package의 판본은 uv.lock으로 고정된다. 실행 단위의 manifest에는 그 판본들이 아니라 uv.lock의 sha256이 적힌다. uv.lock은 코드 경로의 내용 hash에 들어 있어 설정을 만든 때와 다르면 실행 준비가 거부한다. 네 라이브러리 밖의 설치된 판본은 견주지 않는다(한계). 이미지 자체를 견주는 도구는 없다.
- 시간과 금액: README.md 8절에 있다. 이 문서에는 적지 않는다.

## 표기

- `<results>`는 저장소 밖의 결과 폴더다. 인스턴스 하나에 하나를 쓴다. 원격 러너가 `<results>/<run id>/`에 run의 사본을 둔다. 결과 파일은 그 안의 `results/`에 있다.
- run id는 영문, 숫자, `_`, `-`다. 같은 인스턴스에서 같은 run id를 다시 쓸 수 없다.
- `<s135-model>`, `<s360-model>`은 인스턴스의 코드 폴더에서 본 모델 snapshot의 상대 경로다. 원격 run의 현재 폴더는 코드 폴더이고 `prepare`가 받은 모델은 다음 자리에 있다.
  - `<s135-model>` = `../../hf/hub/models--HuggingFaceTB--SmolLM2-135M-Instruct/snapshots/12fd25f77366fa6b3b4b768ec3050bf629380bac`
  - `<s360-model>` = `../../hf/hub/models--HuggingFaceTB--SmolLM2-360M-Instruct/snapshots/a10cc1512eabd3dde888204e902eca88bddb4951`
- 인스턴스의 앞 run의 결과는 `../../runs/<run id>/results`다.
- 원격 명령의 접속 정보는 환경 변수(`FCL_REMOTE_HOST`, `FCL_REMOTE_PORT`, `FCL_REMOTE_USER`, `FCL_REMOTE_KEY_FILE`, `FCL_REMOTE_KNOWN_HOSTS`, 선택 `FCL_REMOTE_DIR`)로만 준다. 값은 저장소에 적지 않는다.
- host의 명령은 저장소 root에서 부른다.

인스턴스를 만들고 끝내는 것은 감독 세션이 한다. 이 저장소의 명령에는 만들거나 끝내는 것이 없다. `<run id>.collected`(run이 OK가 아니면 `<run id>.collected-not-ok`) 표지를 사람이 본 뒤에 끝낸다. 예외: lost나 invalid인 run이 있는 인스턴스에는 그 run의 `<run id>.collected` 표지가 생기지 않을 수 있다. 그때는 감독 세션이 받은 사본과 회수 기록을 확인한 뒤에 끝낸다(「원격 run 하나를 다루는 법」의 (2)).

## 원격 run 하나를 다루는 법

아래 단계의 `launch` 한 번마다 같은 방식으로 지켜보고 거둔다.

```bash
.venv/bin/python -m experiments.p1.remote watch --run-id <run-id> --results-dir <results> --interval-s 60
.venv/bin/python -m experiments.p1.remote collect --run-id <run-id> --results-dir <results>
```

- `watch`가 종료 코드 4(최대 시간)로 끝나도 원격 작업은 계속 돈다. 같은 run id로 `watch`를 다시 부른다.
- `collect`의 종료 코드 3은 사본은 받았지만 run이 OK가 아니라는 뜻이고, `watch`의 종료 코드 5는 run의 상태가 lost, invalid, missing이라는 뜻이다. 까닭을 `<results>/<run id>/log.txt`(받지 못했으면 `<results>/.partial/<run id>/log.txt`)에서 본다.
- 상태가 done으로 확인되지 않은 run(running, lost, invalid, 상태를 알 수 없는 것이 든다)이 인스턴스에 있으면 `prepare`와 `launch`(`all`의 launch 단계 포함)가 거부한다. running이면 같은 run id로 `watch`를 불러 끝나기를 기다린 뒤 거둔다. 상태를 알 수 없으면 다시 묻는다. lost와 invalid는 거둬도 풀리지 않는다(아래 (2)).
- `launch`(또는 `all`의 launch 단계)가 0이 아닌 코드로 끝났으면 원격 작업이 이미 떴을 수 있다. 다른 run id로 다시 띄우지 말고 같은 run id로 `watch`를 부른다. `watch`가 5로 끝나고 상태가 missing이면 그 run은 뜨지 않은 것이다.
- 결과 폴더(`<results>`) 하나에 `remote` 명령은 한 번에 하나만 돌린다. `watch`가 도는 동안 `collect`를 따로 부르지 않는다.
- 거둔 뒤 `<results>/session.json`의 `runs`에서 그 run id의 `code_commit`이 보낸 commit(`prepare`를 부른 때의 `git rev-parse HEAD`)과 같은지 본다. 다르면 그 run을 근거로 쓰지 않는다. run은 마지막 `prepare`가 보낸 코드로 돈다.
- 끝까지 OK로 돌지 못한 run은 상태로 갈라 다음 넷을 따른다. 상태는 `watch`의 출력에 있다.
  - (1) 상태가 done인데 run이 OK가 아니다(명령이 실패했거나 `--expect`의 파일이 없다). `watch`는 종료 코드 0으로 끝나고 `collect`가 종료 코드 3을 내며 표지는 `<run id>.collected-not-ok`다. 같은 run id는 다시 쓸 수 없으므로 같은 인스턴스에서 새 run id로 띄운다. shard를 도는 run(보정, 판정, 되풀이)은 `--resume-run <앞 run id>`를 더해 끝난 shard를 이어받는다.
  - (2) 상태가 lost나 invalid다(`watch`의 종료 코드 5 가운데 missing이 아닌 것). 그 인스턴스에서는 `prepare`도 새 `launch`도 할 수 없다. 도구가 거부하고 풀어 주는 명령이 없다.
    - 받은 것을 `collect`로 거둔다. DONE이 없거나 틀려 `collect`는 종료 코드 1로 끝나고 `<run id>.collected` 표지가 생기지 않을 수 있다. 사본은 `<results>/.partial/<run id>/`에, 결과 파일은 그 안의 `results/`에 남고, 끝난 shard만 센다(그 shard 폴더의 DONE이 OK이고 파일이 DONE과 같은 것이다. 덜 끝난 것은 다시 돈다).
    - 감독 세션은 받은 사본과 `<results>/session.json`의 `runs`에 적힌 회수 기록을 확인한 뒤 인스턴스를 끝낸다.
    - 새 인스턴스(새 결과 폴더)에서 잇는다. 판정과 되풀이는 `plan --remaining-from <results>/.partial/<run id>/results`가 낸 shard만 `--shards`로 돌고, 보정은 처음부터 돈다. shard가 없는 run(첫 실측, 세계 만들기, 실행 설정 만들기)도 처음부터 돈다. 받은 폴더에 shard 폴더가 하나도 없으면 `plan --remaining-from`은 거부한다. 그때는 모두 남은 것이다.
  - (3) 인스턴스에서 run 폴더를 손으로 옮기거나 지워 거부를 푸는 절차는 없다. 옮기면 `--resume-run`이 끝난 shard를 찾지 못한다.
  - (4) lost는 원격 명령이 멈췄다는 뜻이 아니다. 감싸개만 없어지고 명령은 돌고 있을 수 있다. 인스턴스를 끝내기 전에는 그 run의 출력을 근거로 쓰지 않는다.

## 시작 전: host 리허설(근거 아님)

돈을 쓰기 전에 같은 명령이 끝까지 도는지 host에서 본다. 무작위 초기화 소형 모델을 쓰므로 결과는 `리허설(근거 아님)`이고 판정의 근거가 아니다. 실제 가중치를 받지 않는다. [rehearse.py](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/rehearse.py)가 `toy_world generate·check`, `runner settings·calibrate·plan·judge·repeat`, `judge score·judge`, `judge.stages --results`를 차례로 부르고 저장한 출력을 대조한다. 판정 뒤에 되풀이 세계를 만들어 되풀이까지 돈다.

```bash
.venv/bin/python -m experiments.p1.spk1.rehearse --out <results>/rehearsal
.venv/bin/python -m experiments.p1.n2 --rehearsal --base-dir tiny=<results>/rehearsal/tiny --out <results>/n2-rehearsal
```

- 통과하면 종료 코드 0이고 `<results>/rehearsal/rehearsal.json`의 `problems`가 비어 있다.
- 한계: 모으기의 정상 경로(예비 성공 뒤의 되풀이를 모으는 것)는 돌지 않는다. 소형 모델에는 예비 성공이 없어 성공이 아닌 칸을 되풀이하므로 마지막 `judge.stages --results`는 멈추고(종료 코드 1), 리허설은 그 까닭이 기대와 같은지만 본다.
- 유료 실행에 쓸 커밋에서 돌린다. 일반 글 파일과 만드는 스크립트는 그 커밋에 이미 있고 (c)는 코드 경로의 내용 hash를 바꾸지 않으므로, (c) 때문에 다시 돌릴 일은 없다. `experiments/p1/spk1/` 아래의 `.py`를 비롯한 코드 경로의 파일을 고친 커밋 뒤에는 새 `--out` 폴더로 다시 돌린다. `rehearsal.json`의 `code_sha256`이 (d)의 보정 설정(`settings-calibration.json`)의 `code_sha256`과 같은지 본다. 다르면 그 리허설은 유료 실행의 코드를 본 것이 아니다.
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
- 끊겼을 때: `watch`, `collect`를 다시 부른다. run이 done인데 OK가 아니면 새 run id로 다시 띄운다(그 run은 처음부터 잰다). lost나 invalid면 「원격 run 하나를 다루는 법」의 (2)대로 새 인스턴스에서 처음부터 잰다. `prepare`가 남긴 `prepare.lock`은 파일에 적힌 PID의 프로세스가 없을 때만 지운다.
  - 끊긴 `prepare` 뒤에는 `probe`로 접속을 확인한 뒤 `prepare`를 다시 부른다. 로컬에서 끊어도 인스턴스 쪽 단계(설치, 받기)는 더 돌 수 있다. `probe`는 그 단계가 남아 있는지를 말하지 않고, 겹친 준비는 서로를 막지 않는다.
- 사람이 하는 일:
  - 첫 run에서 `nvidia-smi`의 compute 앱 목록에 실측 프로세스가 보이는지 확인한다. 보이지 않으면 GPU 메모리 칸은 근거가 아니다.
  - 인스턴스 이미지에 `HF_HUB_CACHE`가 미리 잡혀 있으면 모델이 `<s135-model>` 자리 밖에 받아져 `prepare`의 모델 확인이 실패한다. 그러면 진행하지 않는다.
  - `n2.json`의 `counts_as_evidence`를 보고, `plan --measurement`의 어림과 M5의 처리량으로 `--procs`와 `--threads`를 정한다. 시간과 금액의 상한은 README.md 8절에 있다.

## (b) 실제 tokenizer로 세계를 만든다

- 입력: `toy_world_spec.md`, 고정 revision의 두 tokenizer(`prepare`가 받은 snapshot의 `tokenizer.json`), seed 1000(보정)과 2000 ~ 2002(판정).
- 모델 호출: 없다. 가중치를 올리지 않는다.
- 출력: `<results>/<world-id>/results/worlds/<세계 id>/`에 `pieces.jsonl`, `questions.jsonl`, `oracle.jsonl`, `world.json`, `plan.json`, `checks.json`. 표준 출력에 세계마다 sha256과 `piece_tokens`.

```bash
.venv/bin/python -m experiments.p1.remote launch --run-id <world-id> --results-dir <results> --expect worlds/toy1-main-2002/checks.json -- bash -c 'python -m experiments.p1.spk1.toy_world generate --split cal --seeds 1000 --tokenizer s135=<s135-model> --tokenizer s360=<s360-model> --out "$FCL_RESULTS_DIR" && python -m experiments.p1.spk1.toy_world generate --split main --seeds 2000 2001 2002 --tokenizer s135=<s135-model> --tokenizer s360=<s360-model> --out "$FCL_RESULTS_DIR"'
.venv/bin/python -m experiments.p1.spk1.toy_world check --world <results>/<world-id>/results/worlds/toy1-main-2000
```

- 끊겼을 때: run이 done인데 OK가 아니면 같은 인스턴스에서 새 run id로 다시 만들고, lost나 invalid면 「원격 run 하나를 다루는 법」의 (2)대로 새 인스턴스에서 다시 만든다. 결정적이라 sha256이 같아야 한다.
- 사람이 하는 일: 종료 코드가 0인지 본다. **조각이 320 token을 넘으면 멈추고** 명세(`toy_world_spec.md`)를 고쳐 커밋한 뒤 세계를 새로 만든다. 점검 기준을 고치지 않는다. 판정 세계를 모델에 한 번이라도 물은 뒤에는 명세를 고치지 않는다.

## (c) 커밋된 일반 글 파일의 확인

- 입력: 저장소의 `experiments/p1/spk1/general_text/general_text.jsonl`과 README.md 7절 「일반 글」에 적힌 sha256.
- 하는 일(감독 세션): 아래 명령이 낸 sha256이 README.md 7절의 값과 같은지 본다. 다르면 멈추고 보고한다. 뒤의 절의 `<general-text-file>`은 `general_text.jsonl`이다.
- 골라서 하는 확인: 두 책의 저장소와 두 기반의 폴더가 있는 곳에서 [RULES.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/general_text/RULES.md)의 명령으로 다시 만들어 `cmp`로 견준다. 하지 않아도 (d)로 갈 수 있다. 했는데 다르면 멈추고 보고한다.
- 모델 호출: 없다.
- 출력: 없다. 고르는 규칙, 만드는 스크립트, 파일은 판정 코드와 같은 commit에 이미 있다.

```bash
sha256sum experiments/p1/spk1/general_text/general_text.jsonl
```

- 끊겼을 때: 다시 확인하면 된다. 파일을 바꾸지 않는다(보정 때의 일반 글과 다르면 (e)의 설정 도구가 거부한다).
- 순서: (d)보다 먼저 확인한다. (c)는 commit을 만들지 않고 코드 경로의 내용 hash를 바꾸지 않는다.

## (d) 보정과 관문

- 입력: (b)의 세계, (c)의 파일, 커밋된 깨끗한 트리.
- 하는 일: 인스턴스를 유료 실행에 쓸 커밋(리허설을 돌린 커밋)으로 다시 맞춘 뒤 보정 설정을 만들고 보정 run을 돈다. 판정 세계를 묻지 않는다.
- 설정을 만드는 곳: 보정 설정과 되풀이 설정은 그 설정으로 돌 인스턴스에서 만든다. 라이브러리 판본과 GPU가 설정에 들어가고, 다르면 실행 준비가 거부한다. 거부의 글이 다른 값을 적는다.
- 호출 수: `plan`의 `calibration`에 적힌 수다(기반이 둘이고 η가 7개면 쓰기 1,960 step, 생성 9,200, 일반 글 forward 5,376, 9개면 2,520 step, 11,600, 6,912). 빈 가지의 일반 글 forward(기반마다 32)와 함수 보존 점검은 따로다. 좁히기로 돈 η만큼 는다.
- 출력: `<results>/<cal-settings-id>/results/settings-calibration.json`, `<results>/<cal-id>/results/`에 shard 폴더, `calibration.json`, `stage.json`.

```bash
.venv/bin/python -m experiments.p1.remote prepare --run-id <prepare-id> --results-dir <results> --repo .
.venv/bin/python -m experiments.p1.remote launch --run-id <cal-settings-id> --results-dir <results> --expect settings-calibration.json -- python -m experiments.p1.spk1.runner settings --phase calibration --worlds-dir ../../runs/<world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --base-dir s135=<s135-model> --base-dir s360=<s360-model>
.venv/bin/python -m experiments.p1.remote launch --run-id <cal-id> --results-dir <results> --expect calibration.json -- python -m experiments.p1.spk1.runner calibrate --settings ../../runs/<cal-settings-id>/results/settings-calibration.json --worlds-dir ../../runs/<world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --base-dir s135=<s135-model> --base-dir s360=<s360-model> --procs <p> --threads <t>
```

- 끊겼을 때: 같은 인스턴스이고 앞 run이 done인데 OK가 아니면 새 run id로 띄우면서 `--resume-run <앞 cal-id>`를 더한다. lost나 invalid면 「원격 run 하나를 다루는 법」의 (2)대로 새 인스턴스에서 처음부터 한다.
- 인스턴스가 바뀌었을 때: 보정은 인스턴스를 바꿔 이을 수 없다(`plan --remaining-from`은 판정과 되풀이의 shard만 낸다). 새 인스턴스에서 보정 설정(`settings --phase calibration`)부터 다시 한다. (b)의 세계도 그 인스턴스에 다시 만든다(sha256이 같아야 한다).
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
- 끊겼을 때(같은 인스턴스이고 앞 run이 done인데 OK가 아닐 때): 새 run id로 `--resume-run <앞 judge-id>`를 더해 띄운다. 끝난 shard는 복사하고 덜 끝난 것은 다시 돈다. lost나 invalid면 그 인스턴스에서 새 run을 띄울 수 없으므로 아래 「인스턴스가 바뀌었을 때」로 간다(「원격 run 하나를 다루는 법」의 (2)).
- 인스턴스가 바뀌었을 때: 끝난 shard 폴더를 옮기지 않는다. 거둔 run 폴더에서 남은 shard를 뽑는다.

```bash
.venv/bin/python -m experiments.p1.spk1.runner plan --settings experiments/p1/spk1/settings/settings-judgement.json --remaining-from <results>/<judge-id>/results
```

  이어 띄운 run이 있으면 (g)의 「주는 run 폴더」대로 고른다. lost나 invalid라 `<results>/<judge-id>/`가 생기지 않은 run은 `<results>/.partial/<judge-id>/results`를 준다(끝난 shard만 센다). 새 인스턴스에는 새 결과 폴더(`<results-2>`)를 쓴다. 같은 커밋으로 `prepare`를 부르고 (b)의 세계를 다시 만든 뒤(sha256이 같아야 한다), `plan`이 낸 shard id만 `--shards <id> <id> ...`로 새 run id에 돈다. 이 run은 `--expect judge/result.json`을 주지 않는다. 다 모이지 않은 run은 채점하지 않는다. GPU 종류와 라이브러리 판본이 설정과 같아야 한다.

- 사람이 하는 일: `stage.json`의 `failed`, `remaining`, `scored`를 본다. `failed`가 있으면 까닭을 보고 멈춘다. 결과를 보고 설정이나 η를 고치지 않는다.

## (g) 거둔 폴더로 다시 채점하고 판정한다

- 입력: 아래 규칙으로 고른 run 폴더의 `results`, (b)의 세계, (c)의 파일, (e)의 설정과 보정 결과. host의 작업 트리는 설정의 코드 내용 hash와 같은 코드여야 한다.
- 주는 run 폴더: 같은 shard가 두 폴더에서 끝나 있으면 `ShardError: ... is finished twice, not choosing`(종료 코드 2)로 멈춘다. 거둔 폴더를 모두 주지 않는다.
  - 한 인스턴스에서 `--resume-run`으로 이은 run들은 그 가운데 **마지막 run 하나**만 준다. 이어 띄울 때 앞 run의 끝난 shard가 그 폴더에 복사된다.
  - 이어 띄운 run의 `log.txt`에 `"copied"` 줄이 없으면 복사를 마치기 전에 멈춘 것이라 shard를 돌지 않았다. 채점에도 다음 `--resume-run`에도 그 run 대신 바로 앞 run을 준다.
  - 다른 인스턴스에서 돈 run(`--shards`)은 함께 준다. 그 인스턴스에서도 이어 띄웠으면 마찬가지로 마지막 run 하나다.
  - (f)의 `plan --remaining-from`에도 같은 규칙을 쓰고, 그때 준 폴더를 여기에도 준다.
  - lost나 invalid라 `<results>/<run id>/`가 생기지 않은 run의 폴더는 `<results>/.partial/<run id>/results`다(끝난 shard만 센다).
- 모델 폴더: `<s135-folder>`, `<s360-folder>`는 이 명령을 부르는 곳에 있는 두 기반의 모델 snapshot 폴더다. 파일의 sha256을 설정과 견주기만 하고 올리지 않는다. 보정에서 걸린 기반의 것도 준다. 하나라도 주지 않으면 `judge`는 판정하지 않는다(종료 코드 2). host에 두 폴더가 없으면 인스턴스를 끝내기 전에 그 인스턴스에서 원격 run으로 `judge`를 부른다. 그때 모델 폴더는 `<s135-model>`과 `<s360-model>`, 세계와 run 폴더는 `../../runs/<run id>/results`의 것이고 `--out`은 그 run의 결과 폴더 안이다. lost나 invalid인 run이 있는 인스턴스는 새 원격 run을 받지 않으므로 이 길이 없다. 그때 host에 두 폴더가 없으면 판정할 수 없다(종료 코드 2). 멈추고 보고한다.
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

  배선 검사가 보지 않는 것은 실행 단위의 기반, 세계, 종류, k와 답 행의 대조, 그리고 control의 행이다. 그것은 `judge`가 읽을 때 종료 코드 2나 INVALID로 본다. 누적 가지의 쓴 조각이 그 판독의 목록과 차례까지 같은지는 배선 검사가 본다.
- 끊겼을 때: 채점 도구는 이미 있는 파일을 덮어쓰지 않는다. `score`의 `--out` 파일이 있거나 `judge`의 `--out` 폴더에 `result.json`이 있으면 `FileExistsError`(종료 코드 2)로 끝난다. 지우지 말고 새 이름(`<results>/scores-2.jsonl`, `<results>/rejudge-2`)을 `--out`에 준다.
- 인스턴스가 바뀌어 폴더가 여럿이면 `results` 폴더(`<results>/<judge-id>/results <results-2>/<judge-id-2>/results`, lost나 invalid인 run은 `.partial` 아래의 것)를 끝에 나란히 준다. 그때는 인스턴스의 판정이 없으므로 다른 `--out`으로 두 번 판정해 견준다.
- 사람이 하는 일: `tables.md`와 `result.json`이 모두 같아야 한다. 다른 값이 있으면 결과를 쓰지 않는다. 배선 검사의 종료 코드와 출력을 본다.

## (h) 보고

- 입력: (f)의 `judge/`나 (g)의 `<results>/rejudge/`에 있는 `tables.md`와 `result.json`, (g)의 `scores.jsonl`과 배선 검사의 출력, run id, 실행 설정. 인스턴스가 바뀌어 `judge/`가 없으면 아래 명령의 두 경로를 `<results>/rejudge/`의 것으로 바꾼다. (g)에서 새 이름을 썼으면 그 이름을 쓴다.
- 출력: 보고 글, 증거 파일의 sha256 목록, 요약 표. 큰 파일과 세계는 저장소 밖에 둔다. 저장소에는 sha256 목록과 요약 표만 둔다. 예외는 (j)에서 커밋하는 판정 결과의 사본 `experiments/p1/spk1/settings/result-judgement.json`이다.
- 모델 호출 수: 없다.
- 끊겼을 때: 없다. `sha256sum`은 읽기만 하므로 다시 부른다.
- 사람이 하는 일:
  - `tables.md`와 `result.json`, run id, 실행 설정의 sha256, 증거 파일의 sha256 목록을 보고한다.
  - 표 A의 판정, 관문에 걸린 조건, 뺀 생성, `aux-batch`의 표시, 재현 수준(README.md 6.4절)을 함께 적는다. 「SPK-1 전체」와 표 D는 NOT RUN이다(첫 부분의 보고다. 되풀이 뒤의 보고는 (j)에 있다).
  - 배선 검사(`rehearse --wiring`)의 결과를 적는다: 조건마다 본 행의 수(`checked_rows`)와 어긋난 행의 수(`misrouted`). 0이 아닌 `rows_without_branch_record`와 `shards_not_checked`도 적는다.
  - 첫 부분만으로 SPK-1 전체를 말하지 않는다.

```bash
sha256sum <results>/<judge-id>/results/judge/result.json <results>/<judge-id>/results/judge/tables.md <results>/scores.jsonl
```

## (i) 다음에 돌 것

(f)나 (g)의 판정 뒤에 무엇을 돌지를 낸다. 규칙은 [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md) 5.2절(시작 조건), 5.3절(전체 판정), 5.5절(적히지 않은 끝)에 있다.

- 입력: (f)의 `judge/result.json`이나 (g)에서 낸 `<results>/rejudge/result.json`. (j) 뒤에는 되풀이의 `result.json`도 함께 준다. 사람이 주는 값 둘(`--base`, `--ol1-measured`).
- 모델 호출 수: 없다.
- 하는 일: host에서 부른다. 첫 부분 뒤에 한 번, (j)의 끝에 두 결과 파일로 다시 한 번 부른다.
- 출력: 표준 출력의 JSON 하나다. 파일을 만들지 않는다. 종료 코드 0은 전체 판정을 냈다는 뜻이고, 1은 멈추고 보고(`stop`에 까닭이 있고 전체 판정과 다음 일이 없다), 2는 인자나 파일이 틀렸다는 뜻(입력 오류)이다.

```bash
.venv/bin/python -m experiments.p1.spk1.judge.stages --results <results>/<judge-id>/results/judge/result.json --base <s135|s360|undecided> --ol1-measured <yes|no>
```

- `--base`는 뒤 실험이 쓰는 기반(정해지지 않았으면 `undecided`)이고 `--ol1-measured`는 OL-1의 측정이 끝났는가다. 둘 다 사람이 준 값이고 출력에 「사람이 준 값」이라고 적힌다. 결과를 보기 전에 정한다. 결과를 보고 바꿔 다시 부르지 않는다.
- `--split-readings <파일>`은 판정 실행 뒤에 등록의 문장이 두 가지로 읽혀 전체 판정이 갈린다고 발견됐을 때 두 읽기를 적어 준다(criteria.md 5.4절 「읽기가 갈릴 때」).
- 출력에서 볼 것: `stop`(멈춤 까닭. 있으면 전체 판정과 다음 일이 없으므로 다음 일을 하지 않는다), `whole`(전체 판정. 글은 `text`), `steps`(칸마다의 다음 일 `action`과 까닭 `why`), `measurement`(OL-1의 메모리·처리량 측정의 다음 일).
- 칸마다의 다음 일은 일곱 가지다. 전체를 멈추는 것은 「멈추고 보고」(`stop`)다.
  - 돈다: 그 칸을 돌 차례다. INVALID인 칸을 다시 도는 것도 여기에 든다.
  - 되풀이한다: 예비 성공이고 그 단계의 판정이 모두 나와 되풀이 세계에서 다시 돈다. 단계 1이면 (j)다.
  - 기다림: 앞선 판정, 되풀이, 측정이 끝나지 않았다. 무엇을 기다리는지는 `why`에 있다.
  - 끝남: 그 칸의 최종 상태가 정해졌다.
  - 다시 측정: 순서 9(원능력 측정 없음)다. 이 코드에는 perplexity만 다시 재는 명령이 없다.
  - 돌리지 않아도 됨: 단계 1에 확인된 성공이 있어 rank와 자리의 칸은 돌지 않아도 된다.
  - 돌리지 않음: 관문이나 `base`와 `ctx`로 정해지는 판정 불가이거나, 앞 단계에 확인된 성공이 있어 돌리지 않는다.
- 단계 2 이후의 칸은 이 코드가 돌리지 않는다. 「돈다」로 나와도 이 문서에는 그 명령이 없다.
- 끊겼을 때: 없다. 읽기만 하므로 다시 부른다.
- 사람이 하는 일: `stop`이 있으면 까닭을 보고하고 멈춘다. 없으면 `whole`의 글을 그대로 적고 칸마다의 다음 일을 본다. 단계 1에 「되풀이한다」인 칸이 있으면 (j)로 간다.

## (j) 단계 1의 되풀이

단계 1의 예비 성공 칸만 되풀이 세계 2003 ~ 2005에서 다시 돈다. 무엇을 묻고 어떻게 판정하는지는 criteria.md 5.3절의 「세계」 표와 「되풀이의 규칙」, [README.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/README.md) 8절의 되풀이 행이 정본이다.

- 입력: (i)의 출력, (g)에서 같다고 확인한 판정의 `result.json`, 커밋한 판정 설정과 보정 결과, (c)의 파일. 아래에서 `<judge-result>`는 그 `result.json`의 경로다(판정 때의 결과 폴더의 `<judge-id>/results/judge/result.json`. 인스턴스가 바뀌어 host에서 판정했으면 `rejudge/result.json`). 이 절의 `<results>`는 되풀이를 도는 인스턴스의 결과 폴더다.
- 모델 호출 수: README.md 8절의 되풀이 행의 식이다. 기반 하나에서 칸 c개일 때 쓰기는 칸마다 120k step, 생성은 4,800 + 4,800c, 일반 글 forward는 768c + 32다. 보기: 기반 하나, 칸 하나(c = 1), k 3이면 쓰기 360 step, 생성 9,600, 일반 글 forward 800이다. 실제 수는 (바)의 `runner plan --settings <되풀이 설정>`이 낸다. 표 밖의 호출(함수 보존 점검, 복원 검사, 조각의 재현)은 따로다.
- 출력: `<results>/<repeat-world-id>/results/worlds/`, `<results>/<repeat-settings-id>/results/settings-repeat.json`, `<results>/<repeat-id>/results/`의 shard 폴더, `stage.json`, `judge/result.json`, `judge/tables.md`(표 D), `<results>/repeat-scores.jsonl`, `<results>/repeat-rejudge/`.
- 끊겼을 때: 원격 run은 (사)를 따른다. host의 채점과 판정은 (g)의 「끊겼을 때」와 같이 새 이름을 `--out`에 준다.

아래 `launch` 한 번마다 「원격 run 하나를 다루는 법」대로 지켜보고 거둔 뒤에 다음 줄로 간다.

### (가) 시작 조건

(i)의 출력에 멈춤이 없고, 단계 1의 칸 가운데 다음 일이 「되풀이한다」인 칸이 있어야 한다. 없으면 (j)를 하지 않는다. 「기다림」이면 그 까닭이 풀릴 때까지 하지 않는다(한 단계의 예비 성공 칸은 한 번에 되풀이한다).

### (나) 인스턴스

판정을 돈 인스턴스가 아니어도 된다. 되풀이 설정을 만든 인스턴스와 같은 GPU 상품, 같은 이미지에서 끝까지 돈다. 되풀이 설정이 그 기계의 라이브러리 판본과 GPU를 고정하고, 다르면 실행기가 모델에 묻기 전에 거부한다. 새 인스턴스에는 새 결과 폴더를 쓴다.

### (다) 판정 결과 파일을 인스턴스에 둔다

원격 러너에는 파일을 올리는 명령이 없다. 그래서 (g)에서 같다고 확인한 판정의 `result.json`의 사본을 `experiments/p1/spk1/settings/result-judgement.json`으로 커밋하고 `prepare`로 보낸다. `.json`이라 코드 경로의 내용 hash는 바뀌지 않는다. 인스턴스가 판정 때와 같아도 이 길 하나만 쓴다.

```bash
mkdir -p experiments/p1/spk1/settings
cp <judge-result> experiments/p1/spk1/settings/result-judgement.json
git add experiments/p1/spk1/settings/result-judgement.json
git commit -m "SPK-1 첫 부분의 판정 결과 사본" -- experiments/p1/spk1/settings/result-judgement.json
.venv/bin/python -m experiments.p1.remote prepare --run-id <prepare-copy-id> --results-dir <results> --repo .
```

### (라) 되풀이 세계

(b)와 같은 꼴로 원격에서 만들고 host에서 점검한다. 판정 세계와 run id가 달라 같은 폴더에 섞이지 않는다.

```bash
.venv/bin/python -m experiments.p1.remote launch --run-id <repeat-world-id> --results-dir <results> --expect worlds/toy1-main-2005/checks.json -- bash -c 'python -m experiments.p1.spk1.toy_world generate --split main --seeds 2003 2004 2005 --repeat-worlds --tokenizer s135=<s135-model> --tokenizer s360=<s360-model> --out "$FCL_RESULTS_DIR"'
.venv/bin/python -m experiments.p1.spk1.toy_world check --world <results>/<repeat-world-id>/results/worlds/toy1-main-2003
.venv/bin/python -m experiments.p1.spk1.toy_world check --world <results>/<repeat-world-id>/results/worlds/toy1-main-2004
.venv/bin/python -m experiments.p1.spk1.toy_world check --world <results>/<repeat-world-id>/results/worlds/toy1-main-2005
```

- 사람이 하는 일: 종료 코드가 0인지 본다. 조각이 320 token을 넘으면 멈추고 보고한다. 판정 세계를 물은 뒤이므로 명세를 고치지 않는다.

### (마) 되풀이 설정

(d)의 보정 설정처럼 인스턴스에서 만든다. 거둔 `settings-repeat.json`을 `experiments/p1/spk1/settings/`에 커밋하고 `prepare`를 다시 부른다. `--ol1-measured`는 (i)에 준 값과 같게 준다. 칸을 손으로 고르거나 설정을 손으로 고치지 않는다.

```bash
.venv/bin/python -m experiments.p1.remote launch --run-id <repeat-settings-id> --results-dir <results> --expect settings-repeat.json -- python -m experiments.p1.spk1.runner settings --phase repeat --settings experiments/p1/spk1/settings/settings-judgement.json --calibration experiments/p1/spk1/settings/calibration.json --results experiments/p1/spk1/settings/result-judgement.json --stage 1 --ol1-measured <yes|no> --worlds-dir ../../runs/<repeat-world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --base-dir s135=<s135-model> --base-dir s360=<s360-model>
cp <results>/<repeat-settings-id>/results/settings-repeat.json experiments/p1/spk1/settings/
git add experiments/p1/spk1/settings/settings-repeat.json
git commit -m "SPK-1 단계 1의 되풀이 실행 설정" -- experiments/p1/spk1/settings/settings-repeat.json
.venv/bin/python -m experiments.p1.remote prepare --run-id <prepare-repeat-id> --results-dir <results> --repo .
```

- 사람이 하는 일: `settings-repeat.json`의 `repeat.cells`가 (i)의 「되풀이한다」 칸과 같은지 본다. 설정 도구가 거부하면(명령의 종료 코드 2. run은 OK가 아니고 까닭은 `log.txt`에 있다) 까닭을 보고 멈춘다.

### (바) 호출 수와 실행

host에서 `runner plan --settings <되풀이 설정>`으로 수를 보고 실행한다. 주는 모델 폴더는 두 기반 모두다. 칸이 없는 기반의 것도 준다(판정과 같다).

```bash
.venv/bin/python -m experiments.p1.spk1.runner plan --settings experiments/p1/spk1/settings/settings-repeat.json
.venv/bin/python -m experiments.p1.remote launch --run-id <repeat-id> --results-dir <results> --expect judge/result.json -- python -m experiments.p1.spk1.runner repeat --settings experiments/p1/spk1/settings/settings-repeat.json --worlds-dir ../../runs/<repeat-world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --base-dir s135=<s135-model> --base-dir s360=<s360-model> --procs <p> --threads <t>
```

- 사람이 하는 일: `stage.json`의 `failed`, `remaining`, `scored`를 본다. `failed`가 있으면 까닭을 보고 멈춘다. 결과를 보고 설정이나 η를 고치지 않는다.

### (사) 끊겼을 때

- 같은 인스턴스이고 앞 run이 done인데 OK가 아니면 새 run id로 `--resume-run <앞 repeat-id>`를 더해 띄운다.
- lost나 invalid면 「원격 run 하나를 다루는 법」의 (2)다.
- 인스턴스가 바뀌면 새 인스턴스에서 같은 커밋으로 `prepare`를 먼저 부르고, 아래 명령이 낸 shard만 `--shards <id> <id> ...`로 돈다. `--remaining-from`에 주는 폴더는 (f)와 (g)의 「주는 run 폴더」대로 고른다. 거두지 못한 run은 `<results>/.partial/<repeat-id>/results`를 준다(끝난 shard만 센다). 되풀이 설정을 다시 만들지 않는다(한 단계의 되풀이는 설정 하나다). 새 인스턴스에서는 (라)의 되풀이 세계를 같은 seed로 다시 만들어 sha256이 설정의 `worlds`와 같은지 본다. 이 부분 실행에는 `--expect judge/result.json`을 주지 않는다((f)처럼 다 모이지 않은 run은 채점하지 않는다).
- 같은 GPU 상품과 이미지를 구하지 못해 실행기가 거부하면 멈추고 보고한다.

```bash
.venv/bin/python -m experiments.p1.spk1.runner plan --settings experiments/p1/spk1/settings/settings-repeat.json --remaining-from <results>/<repeat-id>/results
```

### (아) 거둔 폴더로 다시 채점하고 판정하고 배선을 본다

(g)의 명령에 되풀이 설정과 되풀이 세계를 준다. 인스턴스의 것과 다시 낸 것이 같아야 한다. 인스턴스가 바뀌어 폴더가 여럿이면 인스턴스의 판정이 없으므로 (g)처럼 run 폴더들을 나란히 주고 서로 다른 새 `--out`으로 두 번 판정해 견준다. 모델 폴더는 (g)처럼 설정의 기반 전부를 준다(칸이 없는 기반의 것도 준다). 배선 검사의 종료 코드와 출력은 (g)처럼 본다. 되풀이 설정에는 되풀이의 run 폴더를 준다. 표 D의 칸이 모두 NOT RUN이면 폴더를 잘못 주었거나 그 폴더에 시작한 쓰기 실행 단위가 하나도 없는 것이다: 준 폴더와 그 run의 `stage.json`을 본다.

```bash
.venv/bin/python -m experiments.p1.spk1.judge score --worlds-dir <results>/<repeat-world-id>/results/worlds --out <results>/repeat-scores.jsonl <results>/<repeat-id>/results
.venv/bin/python -m experiments.p1.spk1.judge judge --settings experiments/p1/spk1/settings/settings-repeat.json --worlds-dir <results>/<repeat-world-id>/results/worlds --general-text experiments/p1/spk1/general_text/<general-text-file> --calibration experiments/p1/spk1/settings/calibration.json --weights s135=<s135-folder> --weights s360=<s360-folder> --out <results>/repeat-rejudge <results>/<repeat-id>/results
cmp <results>/<repeat-id>/results/judge/tables.md <results>/repeat-rejudge/tables.md
diff <results>/<repeat-id>/results/judge/result.json <results>/repeat-rejudge/result.json
.venv/bin/python -m experiments.p1.spk1.rehearse --wiring <results>/<repeat-id>/results --worlds-dir <results>/<repeat-world-id>/results/worlds
```

### (자) 모으기

(i)의 명령에 판정의 `result.json`과 되풀이의 `result.json`을 함께 준다. `--base`와 `--ol1-measured`는 (i)에 준 값 그대로다. 인스턴스가 바뀌어 host에서 판정했으면 되풀이의 것은 `<results>/repeat-rejudge/result.json`이다. 한 단계의 되풀이는 모든 run을 한 번에 판정한 결과 파일 하나로 준다. 나눠 판정한 파일 둘을 함께 주면 「한 칸의 결과가 둘이다」로 멈춘다.

```bash
.venv/bin/python -m experiments.p1.spk1.judge.stages --results <judge-result> <results>/<repeat-id>/results/judge/result.json --base <s135|s360|undecided> --ol1-measured <yes|no>
```

### (차) 보고

- 사람이 하는 일: 아래를 보고한다.
  - 칸마다의 최종 상태((자)의 `whole.states`): 확인된 성공, 중간(「되풀이에서 성공하지 못함」이 붙는다), 판정 불가, 되풀이 대기. 그 밖의 상태는 출력에 있는 대로 적는다.
  - 단계 1에서 되풀이한 칸의 수와 그 가운데 다시 성공한 칸의 수(`whole.repeats`의 단계 1).
  - 표 D.
  - 「진단 실행: NOT RUN(증강 (나)의 절차가 등록되지 않음)」. 확인된 성공이 있으면 「세계가 쉬운지는 보지 않았다」(`diagnostic_run`).
  - 판정과 되풀이의 라이브러리 판본, GPU, 보조 묶음 크기를 나란히(`environments`).
  - 코드 경로의 내용 hash의 목록(`codes`).
  - 설정과 결과 파일의 sha256.
  - 전체 판정은 (자)의 `whole.text` 그대로 적는다. 「진행 중」이 붙었으면 붙인 채로 적는다.
- 되풀이의 결과 파일이 적은 판정 결과 파일의 sha256과 판정 설정의 sha256이 함께 모으는 판정 결과 파일의 것과 다르거나 그 기록이 없으면 단계 계획의 명령이 멈춰 보고한다. 되풀이 설정을 만들 때 준 판정 결과 파일을 그대로 준다.
- 단계 계획의 명령이 종료 코드 1인데 표준 출력에 멈춤의 까닭이 없으면 도구의 오류다: 표준 오류의 글과 함께 보고한다.

```bash
sha256sum experiments/p1/spk1/settings/settings-judgement.json experiments/p1/spk1/settings/settings-repeat.json experiments/p1/spk1/settings/result-judgement.json <results>/<repeat-id>/results/judge/result.json <results>/<repeat-id>/results/judge/tables.md <results>/repeat-scores.jsonl
```

되풀이 칸이 INVALID면 두 경우를 가른다(criteria.md 5.3절의 「한 번에」와 같다. 아래의 3절은 criteria.md의 것이다).

- 실행 단위가 OK로 끝나지 않은 것(끊김, 실패)은 같은 설정으로 남은 실행 단위만 다시 돈다. 남은 실행 단위(shard)는 `plan --settings <되풀이 설정> --remaining-from …`이 낸다. 그 shard만 다시 돌고((사)), 다시 판정한 되풀이의 `result.json` 하나만 (자)에 준다. 앞의 INVALID가 든 결과 파일을 함께 주면 한 칸의 결과가 둘이라 멈춘다.
- 실행 단위는 OK로 끝났는데 읽을 때 3절의 순서 1이 된 것은 그 실행 단위만 바꿔 도는 길을 두지 않는다: 멈추고 까닭을 보고한다. 되풀이뿐 아니라 보정(종료 코드 1)과 판정(순서 1)에서도 도구로 그 shard만 바꿔 돌 수 없다. 끝난 shard는 `--remaining-from`에 나오지 않고 `--resume-run`이 그대로 복사하며, 따로 돈 폴더를 함께 주면 「finished twice」로 멈춘다. INVALID로 닫힌 shard를 같은 설정으로 다시 돌아도 같은 값이면 멈추고 보고한다.

## 사람이 하는 일과 도구가 하는 일

| 단계 | 사람(감독 세션) | 도구 |
|---|---|---|
| 리허설 | 부르고 `rehearsal.json`을 본다 | 명령 실행과 대조 |
| (a) | 인스턴스 만들고 접속 정보 주기, 메모리·GPU 확인, `--procs`와 `--threads` 정하기 | 환경 설치, 모델 받기, 실측, 표 |
| (b) | 종료 코드와 `piece_tokens` 보기, 넘으면 명세 고치기 | 세계 만들기와 점검 |
| (c) | 파일의 sha256을 README.md 7절의 값과 견주기 | sha256 셈하기, 형식과 길이 검사(실행 때) |
| (d) | `stopped_at_gate` 보기 | 관문과 η 고르기 |
| (e) | 검토 확인, 묶음 크기 정하기, 커밋 | 설정 만들기 |
| (f) | 지켜보기, 끊기면 잇기 | 실행, 판정 |
| (g) | 값 견주기, 배선 검사의 종료 코드와 출력 보기 | 채점, 판정, 배선 검사 |
| (h) | 보고, 인스턴스 끝내기 | 표 |
| (i) | `--base`와 `--ol1-measured` 정하기, `stop`과 칸마다의 다음 일 보기 | 전체 판정과 다음 일 셈하기 |
| (j) | 판정 결과 사본과 되풀이 설정 커밋, 칸 확인, 지켜보기, 값 견주기, 보고 | 되풀이 세계와 설정, 실행, 채점, 판정, 배선 검사, 모으기 |

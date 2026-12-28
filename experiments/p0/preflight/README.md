# 유료 실행 전의 전수 검사 (V0-19, V0-36)

**상태:** 시험용 소형 tokenizer로 도구가 도는 것만 확인했다. 실제 모델의 tokenizer로는 **NOT RUN**이다. 시험용 tokenizer의 통과는 실제 tokenizer에서도 통과한다는 뜻이 아니다. 이름의 token 수, 조각의 길이, 칸의 경계가 tokenizer에 따라 달라지고 그에 따라 세계도 달라진다.

모델을 부르기 전에 합성 세계 자체를 검사한다. 세계가 표면 단서로 풀리거나 정답이 새면 그 위의 모든 실행이 뜻을 잃기 때문이다. 이 명령은 CPU만 쓰고 가중치와 네트워크를 쓰지 않는다. 점검의 뜻과 기준은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §3.6, §7.1과 [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md) §7에 있다.

## 실제 tokenizer로 돌리는 순서

1. **파일을 준비한다.** 폴더 하나에 `tokenizer.json`을 둔다. 읽는 파일은 이것 하나이고 가중치와 설정 파일은 필요 없다. run manifest에 고정할 모델 revision에서 받은 것이어야 한다. 그 파일의 SHA-256을 적어 둔다.
2. **깨끗한 commit에서 돌린다.** `git status --porcelain`이 비어 있는지 보고 commit hash를 적는다.

   ```
   PYTHONDONTWRITEBYTECODE=1 .venv/bin/python experiments/p0/preflight/run_preflight.py \
     --tokenizer <tokenizer 폴더> --seeds 5 --out <새 폴더>
   ```

   train(seed 0부터)과 dev(seed 1000000부터)의 세계를 다섯씩 만들어 감사한다. `--out`은 아직 없는 폴더이고 저장소 밖에 둔다.
3. **`summary.json`을 읽는다.** 나와야 하는 값은 아래 표다.
4. **봉인을 만든 뒤에는 한 번 더 돌린다.** 봉인 파일과 기대 hash를 `--seal-file`과 `--expected-seal`로 주면 sealed의 이름과 틀도 견준다. sealed 세계는 만들지 않는다.

| 자리 | 나와야 하는 값 |
|---|---|
| `tokenizer.sha256` | 1에서 적어 둔 hash |
| `worlds` | 열 줄이고 모두 `exit_code` 0, `failed` 빈 배열 |
| `splits` | `failed` 빈 배열. `not_run`은 봉인이 없으면 `sealed-materials` 하나, 있으면 빈 배열 |
| `merged.dev`의 `L3` | `status` PASS, `value.over` 0 |
| `exit_code` | 봉인을 주었으면 0, 주지 않았으면 4 |

`L3`의 기준은 dev 다섯 세계를 합쳐 렌더링, 칸, 과제 종류마다 건다. revise의 마지막 언급 0.60 이하, combine·transfer·revise의 함께 나온 값 0.40 이하, 최빈 0.35 이하다. train의 점수와 값 영역 전체를 후보로 한 점수는 보고할 값이다.

## 종료 코드

| 값 | 뜻 | 할 일 |
|---|---|---|
| 0 | 돌아야 하는 점검이 모두 돌고 통과했다 | 다음으로 간다 |
| 1 | 어긋난 점검이 있거나 세계를 만들지 못했다 | 멈춘다. `failed`에 적힌 점검을 `audit/<세계>.json`이나 `audit/splits.json`의 `findings`에서 본다 |
| 2 | 인자가 틀렸거나 봉인이 맞지 않아 거부했다 | 인자를 고친다 |
| 4 | 어긋난 것은 없지만 돌지 않은 비교가 있다 | 봉인 전이면 `splits.not_run`이 `sealed-materials` 하나뿐인지 본다. 그 밖의 것이 있으면 멈춘다 |

## 다음으로 가는 조건

- dev 세계만 쓰는 리허설과 유료 인스턴스: 종료 코드가 0이거나, 4이면서 돌지 않은 비교가 `sealed-materials` 하나뿐이다.
- sealed 세계를 쓰는 실행: 봉인을 주고 돌린 종료 코드가 0이다.
- 어긋난 것이 있으면 생성기를 고치고 생성기 판을 올린 뒤 처음부터 다시 돌린다. 기준을 고쳐 통과시키지 않는다.

`audit/<세계>.json`의 L1, L2, L6, L7, L8, L9는 늘 NOT RUN이고 까닭이 함께 적힌다. 모델이나 봉인이 필요하거나 다른 시험이 보는 점검이며, 이 명령의 통과에 들지 않는다.

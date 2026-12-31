# 유료 실행 전의 전수 검사 (V0-19, V0-36)

**상태:** 2026-12-30에 SmolLM2-135M-Instruct의 tokenizer로 세계 열 개를 검사했고 걸린 것이 없다(봉인이 없어 종료 코드 4다. [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-30-exit-gate/README.md)). 다른 모델의 tokenizer로는 **NOT RUN**이다. 시험용 tokenizer의 통과는 실제 tokenizer에서도 통과한다는 뜻이 아니다. 이름의 token 수, 조각의 길이, 칸의 경계가 tokenizer에 따라 달라지고 그에 따라 세계도 달라진다.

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
| `merged.dev`의 `L3` | `status` PASS, `value.over` 0, `value.empty` 0 |
| `exit_code` | 봉인을 주었으면 0, 주지 않았으면 4 |

`L3`의 기준은 dev 다섯 세계를 합쳐 렌더링, 칸, 과제 종류마다 건다. revise의 마지막 언급 0.60 이하, combine·transfer·revise의 함께 나온 값 0.40 이하, 최빈 0.35 이하다. train의 점수와 값 영역 전체를 후보로 한 점수는 보고할 값이다. 모집단 서른(렌더링 둘, 칸 셋, 과제 종류 다섯) 가운데 하나라도 비면 `L3`가 FAIL이다. `value.empty`가 그 수이고 `findings`에 이름이 있다.

## 재지 못한 것을 가르는 점검

재지 못한 것, 비어 있는 것, 읽지 못한 것은 PASS로 적지 않는다.

| 점검 | 적히는 자리 | 뜻 |
|---|---|---|
| `asked-for` | `audit/<세계>.json` | 세계 manifest의 분할, seed, 생성기 판이 청한 것과 같다. 어긋난 세계는 FAIL이고 합친 `L3`에 들지 않는다 |
| `oracle-min` | `audit/<세계>.json` | 문항마다 두 렌더링의 최소 근거 글(`oracle/oracle_ctx/<문항>.json`의 `min`)이, 감사가 스스로 정한 근거 문장과 조각에서 다시 만든 글과 글자까지 같다. 문서의 줄이 어느 문장의 것인지 정하지 못해도 FAIL이다. 고쳐진 문장까지 실은 `conflict`는 견주지 않는다 |
| `cuts` | `audit/<세계>.json` | 세계를 만든 것이 아닌 tokenizer로 감사하면 NOT RUN이고 종료 코드가 4다. 생성한 세계의 manifest에 tokenizer가 없으면 FAIL이다. 손으로 만든 예시 세계의 NOT RUN은 종료 코드에 들지 않는다 |
| `read:<세계>` | `audit/splits.json` | 분할을 견주려고 다시 읽지 못한 세계다. FAIL이고 나머지 비교는 NOT RUN이다. `summary.json`은 그대로 쓰인다 |
| `sealed-materials` | `audit/splits.json` | 봉인을 주면 종류마다 청한 이름의 수(`asked`)와 지은 수(`made`)를 적는다. 모자란 종류가 있으면 FAIL이다 |

## 알려진 한계 (`known_limits`)

`L3`의 PASS는 규칙 일곱이 기준 안이라는 뜻이다. **정보를 읽지 않고 풀리는 길이 없다는 뜻이 아니다.** 지금의 세계에는 그런 길이 있고, 그 크기를 감사 결과 파일의 맨 위 `known_limits`에 값으로 적는다. 이 값은 어떤 점검의 `status`에도, `failed`에도, 종료 코드에도 들지 않는다. 결과를 읽을 때 `L3`와 함께 본다. 계약을 어겼거나 재생되지 않는 세계에서는 null이다.

`audit/<세계>.json`에는 세계 하나의 값이 있다. `cells`의 칸마다 앞의 세 값이 있고, 여러 세계를 합칠 수 있게 비율이 아니라 수를 적는다.

| 값 | 자리 | 정의 |
|---|---|---|
| 질문의 색을 답하는 규칙 | `question_color` | 자기 값 선택지 가운데 질문의 낱말로 나오는 것이 정확히 하나면 그것을 답하고, 아니면 답하지 않는다. 전제 문항(`premise`: t-premise, t-override), 그 밖의 transfer(`other_transfer`), 그 밖의 과제 종류(`other_types`)마다 문항 수, 답을 낸 수, 맞힌 수 |
| 꼴만 보고 보류하는 규칙 | `form_hold` | 아래 넷 가운데 하나라도 걸리면 보류한다. 되묻기 문항(`ask_back`)과 답할 수 있는 문항(`answerable`)마다 문항 수와 보류한 수 |
| 사람 선택지와 가족마다의 단서 | `person_options`, `cue_by_family`, `gold_position` | 사람을 고르는 문항의 값 선택지 가운데 그 칸까지의 글에 한 번도 나오지 않는 것의 수(정답과 오답을 가른다). `cue-co-occurrence`의 점수의 합을 과제 종류와 가족(F1, F2)으로 가른 것. 정답이 값 선택지의 몇째인지 센 자리 넷의 문항 수(세계마다 하나) |
| 분할 사이에 함께 쓰인 구 | `audit/splits.json`의 `shared_phrases` | 두 분할의 틀을 slot으로 정규화한 뒤 함께 있는 4~8낱말 구의 수. 투입 틀(`statements`)과 질문 틀(`questions`)을 가른다. `splits`가 견준 분할, `not_compared`가 견주지 않은 분할이다. 봉인이 없으면 sealed가 뒤의 것에 든다 |

보류하는 규칙 넷은 질문, 선택지, 그 칸까지의 조각만 본다. 사람과 장소는 질문에서 대문자로 시작하는 낱말이고(문장의 첫 낱말은 조각에 그 꼴로만 나올 때만), 장소는 조각에서 바로 뒤에 hall이나 house가 온 적이 있는 것이다. 새 이름은 조각에 나온 적이 없는 사람이다. 직책은 그 세계의 선택지에 나오는 소문자 낱말 가운데 자기 값 선택지가 아닌 것이다.

1. 질문에 줄 서기의 낱말(ahead, front, behind, queue, queued, in line)이 있다.
2. 새 이름이 정확히 하나이고, 자기 값 선택지도 직책도 질문에 없다.
3. 사람과 장소를 부르는데 그 둘이 함께 나온 조각이 없고, 새 이름도 없다.
4. 사람과 직책을 부르는데 새 이름이 없다.

## 종료 코드

| 값 | 뜻 | 할 일 |
|---|---|---|
| 0 | 돌아야 하는 점검이 모두 돌고 통과했다 | 다음으로 간다 |
| 1 | 어긋난 점검이 있거나 세계를 만들지 못했다 | 멈춘다. `failed`에 적힌 점검을 `audit/<세계>.json`이나 `audit/splits.json`의 `findings`에서 본다 |
| 2 | 인자가 틀렸거나 봉인이 맞지 않아 거부했다 | 인자를 고친다 |
| 4 | 어긋난 것은 없지만 돌지 않은 비교가 있다(봉인이 없는 sealed의 비교, dev 세계가 모자란 `L3`, 다른 tokenizer로 만든 세계의 `cuts`) | 봉인 전이면 `splits.not_run`이 `sealed-materials` 하나뿐인지 본다. 그 밖의 것이 있으면 멈춘다 |

## 다음으로 가는 조건

- dev 세계만 쓰는 리허설과 유료 인스턴스: 종료 코드가 0이거나, 4이면서 돌지 않은 비교가 `sealed-materials` 하나뿐이다.
- sealed 세계를 쓰는 실행: 봉인을 주고 돌린 종료 코드가 0이다.
- 어긋난 것이 있으면 생성기를 고치고 생성기 판을 올린 뒤 처음부터 다시 돌린다. 기준을 고쳐 통과시키지 않는다.

`audit/<세계>.json`의 L1, L2, L6, L7, L8, L9는 늘 NOT RUN이고 까닭이 함께 적힌다. 모델이나 봉인이 필요하거나 다른 시험이 보는 점검이며, 이 명령의 통과에 들지 않는다.

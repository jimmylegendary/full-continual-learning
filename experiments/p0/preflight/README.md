# 유료 실행 전의 전수 검사 (V0-19, V0-36)

**상태:** 2026-12-30에 앞 판(`fcl-world-1.1`)의 세계 열 개를 SmolLM2-135M-Instruct의 tokenizer로 검사했고([README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-30-exit-gate/README.md)), 2026-12-31~2027-01-01에 현 판(`fcl-world-1.2`)의 세계 스물다섯(dev 20, train 5)을 같은 tokenizer로 검사해 아래 다섯 지름길 점검과 `L3`가 모두 통과했다(봉인이 없어 종료 코드 4다. [README.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/README.md)). 다른 모델의 tokenizer로는 **NOT RUN**이다. 시험용 tokenizer의 통과는 실제 tokenizer에서도 통과한다는 뜻이 아니다. 이름의 token 수, 조각의 길이, 칸의 경계가 tokenizer에 따라 달라지고 그에 따라 세계도 달라진다.

모델을 부르기 전에 합성 세계 자체를 검사한다. 세계가 표면 단서로 풀리거나 정답이 새면 그 위의 모든 실행이 뜻을 잃기 때문이다. 이 명령은 CPU만 쓰고 가중치와 네트워크를 쓰지 않는다. 점검의 뜻과 기준은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §3.6, §7.1과 [data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md) §7에 있다.

## 실제 tokenizer로 돌리는 순서

1. **파일을 준비한다.** 폴더 하나에 `tokenizer.json`을 둔다. 읽는 파일은 이것 하나이고 가중치와 설정 파일은 필요 없다. run manifest에 고정할 모델 revision에서 받은 것이어야 한다. 그 파일의 SHA-256을 적어 둔다.
2. **깨끗한 commit에서 돌린다.** `git status --porcelain`이 비어 있는지 보고 commit hash를 적는다.

   ```
   PYTHONDONTWRITEBYTECODE=1 .venv/bin/python experiments/p0/preflight/run_preflight.py \
     --tokenizer <tokenizer 폴더> --dev 20 --train 5 --out <새 폴더>
   ```

   dev의 첫 seed부터 스물, train의 첫 seed부터 다섯을 만들어 감사한다. 두 수는 기본값이다. `--dev-from <seed>`를 주면 dev를 그 seed부터 만든다. 만들 seed가 모두 dev의 첫 범위 안이 아니면 세계를 만들기 전에 거부한다. `--out`은 아직 없는 폴더이고 저장소 밖에 둔다.
3. **`summary.json`을 읽는다.** 나와야 하는 값은 아래 표다.
4. **봉인을 만든 뒤에는 한 번 더 돌린다.** 봉인 파일과 기대 hash를 `--seal-file`과 `--expected-seal`로 주면 sealed의 이름과 틀도 견준다. sealed 세계는 만들지 않는다.

| 자리 | 나와야 하는 값 |
|---|---|
| `tokenizer.sha256` | 1에서 적어 둔 hash |
| `worlds` | 스물다섯 줄이고 모두 `exit_code` 0, `failed` 빈 배열 |
| `splits` | `failed` 빈 배열. `not_run`은 봉인이 없으면 `sealed-materials` 하나, 있으면 빈 배열 |
| `merged.dev`의 `L3`, `question-color`, `form-hold`, `form-share`, `piece-hold-cues`, `color-option-balance` | `status` PASS, `value.over` 0, `value.empty` 0 |
| `merged.dev`와 `merged.train`의 `generator-version` | `status` PASS |
| `merged.train`의 `question-color` | `status` PASS, `value.over` 0, `value.empty` 0 |
| `exit_code` | 봉인을 주었으면 0, 주지 않았으면 4 |

`L3`의 기준은 dev 세계를 다섯 이상 합쳐 렌더링, 칸, 과제 종류마다 건다. 기준이 걸린 규칙은 셋이다. revise의 마지막 언급 0.60 이하, combine·transfer·revise의 함께 나온 값 0.40 이하, 최빈 0.35 이하다. train의 점수와 값 영역 전체를 후보로 한 점수는 보고할 값이다. 모집단 서른(렌더링 둘, 칸 셋, 과제 종류 다섯) 가운데 하나라도 비면 `L3`가 FAIL이다. `value.empty`가 그 수이고 `findings`에 이름이 있다. `value.transfer_cue`는 transfer의 함께 나온 값을 칸마다 문항 수와 점수의 합으로 적은 것이다. 합은 반올림하지 않은 기약분수의 글이다.

## 알려진 지름길의 문턱

정보를 읽지 않거나 조각의 표면 표지·색 어휘 편향만 보고 맞히거나 보류하는 알려진 길 다섯을 판정한다.

| 점검 | 문턱 | 판정하는 모집단 |
|---|---|---|
| `question-color` | 정답이 질문에 낱말로 나오는 transfer 문항이 여섯 칸 모두에서 0 | 만든 세계 하나하나, 합친 dev, 합친 train |
| `form-hold` | 보류하는 규칙 넷과 그 합(`any`)마다, 되묻기 문항을 보류한 몫에서 답할 수 있는 문항을 보류한 몫을 뺀 차가 여섯 칸 모두에서 0.20 이하 | dev 스물 이상을 합친 것 |
| `form-share` | over2 칸 둘에서 질문의 꼴의 묶음 여덟마다 되묻기 문항의 몫이 0.08 이상 0.24 이하. in과 near 칸은 값만 낸다 | dev 스물 이상을 합친 것 |
| `piece-hold-cues` | 조각 단위 보류 표지 다섯(`twice`, `name_first`, `once`, `never_alone`, `any`)의 되묻기·답 가능 보류 몫 차가 여섯 칸 모두에서 0.20 미만(0.10 이상은 경고 기록) | dev 스물 이상을 합친 것 |
| `color-option-balance` | 답 가능한 색 문항에서 제시 횟수(`offered`)가 30 이상인 색마다 정답 몫(`gold / offered`)이 0.15 이상 0.35 이하(제시 30 미만은 미판정) | dev 스물 이상을 합친 것 |

비교는 분수로 한다(`form-hold`·`form-share`·`color-option-balance`는 경계 포함, `piece-hold-cues`는 0.20 엄격 미만). `value.cells`에 칸마다의 분자, 분모, 비율이 있고, 어긋난 자리는 `findings`에 있다. 판정하는데 문항이 없는 모집단이나 빠진 칸이 있으면 FAIL이고 `value.empty`가 그 수다. 판정하지 않는 자리(세계 하나, 합친 train, 스물보다 적은 dev)에서는 `question-color` 밖의 넷이 REPORT다. 0.20은 `L3`의 0.40과 같은 엄하기다: 0.40은 우연 0.25에서 남은 0.75의 0.20만큼 위이고, 차는 우연이 0이다.

**이 다섯의 PASS는 판정하는 알려진 길들이 문턱 안이라는 뜻뿐이다.** 다른 길이 있는지는 보지 않는다.

## 재지 못한 것을 가르는 점검

재지 못한 것, 비어 있는 것, 읽지 못한 것은 PASS로 적지 않는다.

| 점검 | 적히는 자리 | 뜻 |
|---|---|---|
| `L3-limits`, `shortcut-limits` | `summary.json`의 `merged.dev` | 합친 dev 세계가 다섯보다 적으면 앞의 것, 스물보다 적으면 뒤의 것이 NOT RUN이고 종료 코드가 4다 |
| `known-limits` | `audit/<세계>.json` | 알려진 한계를 재다가 멈췄을 때만 있다. FAIL이고 까닭을 적는다. `known_limits`는 null이고 위의 세 점검은 NOT RUN이다 |
| `generator-version` | `audit/splits.json`, `summary.json`의 `merged` | 세계가 모두 지금의 생성기 판이다. 하나라도 다르면 FAIL이고 세계마다의 판을 적는다. 모두 같은 옛 판이어도 FAIL이다. 손으로 만든 예시 세계만의 묶음은 지난다 |
| `near-names` | `audit/<세계>.json` | 이름이 가까운 쌍이 하나도 없으면 FAIL이다(생성기는 세계마다 넣는다). 손으로 만든 예시 세계에서는 NOT RUN이고 종료 코드에 들지 않는다 |
| `seeds`, `F3-in-train` | `audit/splits.json` | 세계가 없으면 `seeds`가 FAIL이다. train 세계가 없으면 `F3-in-train`이 NOT RUN이고 종료 코드가 4다 |
| `asked-for` | `audit/<세계>.json` | 세계 manifest의 분할, seed, 생성기 판이 청한 것과 같다. 어긋난 세계는 FAIL이고 합친 점검에 들지 않는다 |
| `oracle-min` | `audit/<세계>.json` | 문항마다 두 렌더링의 최소 근거 글(`oracle/oracle_ctx/<문항>.json`의 `min`)이, 감사가 스스로 정한 근거 문장과 조각에서 다시 만든 글과 글자까지 같다. 문서의 줄이 어느 문장의 것인지 정하지 못하거나, 되묻기 문항이라도 그 렌더링에서 문항의 근거를 정하지 못하면 FAIL이다. 고쳐진 문장까지 실은 `conflict`는 견주지 않는다 |
| `cuts` | `audit/<세계>.json` | 세계를 만든 것이 아닌 tokenizer로 감사하면 NOT RUN이고 종료 코드가 4다. 생성한 세계의 manifest에 tokenizer가 없으면 FAIL이다. 손으로 만든 예시 세계의 NOT RUN은 종료 코드에 들지 않는다 |
| `read:<세계>` | `audit/splits.json` | 분할을 견주려고 다시 읽지 못한 세계다. FAIL이고 나머지 비교는 NOT RUN이다. `summary.json`은 그대로 쓰인다 |
| `sealed-materials` | `audit/splits.json` | 봉인을 주면 종류마다 청한 이름의 수(`asked`)와 지은 수(`made`)를 적는다. 모자란 종류가 있으면 FAIL이다. 이름을 하나도 견주지 못했으면 NOT RUN이고 종료 코드가 4다 |

## 알려진 한계 (`known_limits`)

`L3`는 규칙 일곱의 점수를 내지만 기준이 걸린 것은 셋이다: revise의 `last-mention`, combine·transfer·revise의 `cue-co-occurrence`, 답할 수 있는 과제 종류 모두의 `freq-D`. PASS는 그 셋이 기준 안이라는 뜻이고, 다른 길로 풀리는지는 말하지 않는다. 그래서 다른 알려진 길의 크기를 감사 결과 파일의 맨 위 `known_limits`에 수로 적는다. `known_limits` 자체에는 상태가 없고 `failed`와 종료 코드에 들지 않는다. 그 가운데 `gold_in_question`, `form_hold_rules`, `form_share`, `piece_hold_cues`, `color_option_balance`는 위의 다섯 점검이 판정하고, 나머지는 판정하지 않으므로 결과를 읽을 때 함께 본다. 계약을 어겼거나 재생되지 않는 세계, 재다가 멈춘 세계에서는 null이다.

`audit/<세계>.json`에는 세계 하나의 값이 있다. `gold_position`과 `color_option_balance` 말고는 `cells`의 칸마다 있고, 여러 세계를 합칠 수 있게 비율이 아니라 수를 적는다.

| 값 | 자리 | 정의 |
|---|---|---|
| 질문에 있는 정답 | `gold_in_question` | transfer 문항의 수(`items`)와 정답이 질문에 낱말로 나오는 수(`found`). 소문자의 낱말 단위로 세고 결과 어휘의 두 꼴은 같은 값이다. `question-color`가 판정한다 |
| 규칙마다의 보류 | `form_hold_rules` | 아래 넷(`queue-words`, `new-name`, `apart`, `known-person-role`)과 그 합(`any`)마다 되묻기 문항(`ask_back`)과 답할 수 있는 문항(`answerable`)의 수와 보류한 수. `form-hold`가 판정한다 |
| 꼴마다의 되묻기 | `form_share` | 질문의 꼴의 묶음 여덟마다 문항 수(`items`)와 되묻기의 수(`ask_back`). 묻는 값과 slot이 같은 두 꼴은 한 묶음(`superior+queue`)이다. 문항의 바탕 파일이 없는 예시 세계는 null이다. `form-share`가 판정한다 |
| 조각 단위 보류 표지 | `piece_hold_cues` | learner 조각 원문에서 센 다섯 표지(`twice`, `name_first`, `once`, `never_alone`, `any`)의 `ask_back`·`answerable`별 문항 수와 걸린 수. `piece-hold-cues`가 판정한다 |
| 색 선택지 균형 | `color_option_balance` | 답 가능한 색 문항을 세계당 1회 집계한 색별 제시 수(`offered`)와 정답 수(`gold`). `color-option-balance`가 판정한다 |
| 질문의 색을 답하는 규칙 | `question_color` | 자기 값 선택지 가운데 질문의 낱말로 나오는 것이 정확히 하나면 그것을 답하고, 아니면 답하지 않는다. 전제 문항(`premise`: t-premise, t-override), 그 밖의 transfer(`other_transfer`), 그 밖의 과제 종류(`other_types`)마다 문항 수, 답을 낸 수, 맞힌 수 |
| 꼴만 보고 보류하는 규칙 | `form_hold` | 아래 넷 가운데 하나라도 걸리면 보류한다. `form_hold_rules`의 `any`와 같은 값이다 |
| 사람 선택지와 가족마다의 단서 | `person_options`, `cue_by_family`, `gold_position` | 사람을 고르는 문항의 값 선택지 가운데 그 칸까지의 글에 한 번도 나오지 않는 것의 수(정답과 오답을 가른다). `cue-co-occurrence`의 점수의 합을 과제 종류와 가족(F1, F2)으로 가른 것. 정답이 값 선택지의 몇째인지 센 자리 넷의 문항 수(세계마다 하나) |
| 분할 사이에 함께 쓰인 구 | `audit/splits.json`의 `shared_phrases` | 두 분할의 틀을 slot으로 정규화한 뒤 함께 있는 4~8낱말 구의 수. 투입 틀(`statements`)과 질문 틀(`questions`)을 가른다. `splits`가 견준 분할, `not_compared`가 견주지 않은 분할이다. 봉인이 없으면 sealed가 뒤의 것에 든다 |

보류하는 규칙 넷은 질문, 선택지, 그 칸까지의 조각만 본다. 사람과 장소는 질문에서 대문자로 시작하는 낱말이고(문장의 첫 낱말은 조각에 그 꼴로만 나올 때만), 장소는 조각에서 바로 뒤에 hall이나 house가 온 적이 있는 것이다. 새 이름은 조각에 나온 적이 없는 사람이다. 직책은 그 세계의 선택지에 나오는 소문자 낱말 가운데 자기 값 선택지가 아닌 것이다.

1. `queue-words`: 질문에 줄 서기의 낱말(ahead, front, behind, queue, queued, in line)이 있다.
2. `new-name`: 새 이름이 정확히 하나이고, 자기 값 선택지도 직책도 질문에 없다. 전제의 꼴은 답할 수 있든 없든 모두 걸린다.
3. `apart`: 사람과 장소를 부르는데 그 둘이 함께 나온 조각이 없고, 새 이름도 없다.
4. `known-person-role`: 사람과 직책을 부르는데 새 이름이 없다.

## 종료 코드

| 값 | 뜻 | 할 일 |
|---|---|---|
| 0 | 돌아야 하는 점검이 모두 돌고 통과했다 | 다음으로 간다 |
| 1 | 어긋난 점검이 있거나 세계를 만들지 못했다 | 멈춘다. `failed`에 적힌 점검을 `audit/<세계>.json`이나 `audit/splits.json`의 `findings`에서 본다 |
| 2 | 인자가 틀렸거나(범위 밖의 seed 포함) 봉인이 맞지 않아 거부했다 | 인자를 고친다 |
| 4 | 어긋난 것은 없지만 돌지 않은 비교가 있다(봉인이 없는 sealed의 비교, dev 세계가 모자란 `L3-limits`와 `shortcut-limits`, 다른 tokenizer로 만든 세계의 `cuts`) | 봉인 전이면 `splits.not_run`이 `sealed-materials` 하나뿐인지 보고, `merged.dev`에 NOT RUN이 없는지 본다. 그 밖의 것이 있으면 멈춘다 |

## 다음으로 가는 조건

- dev 세계만 쓰는 리허설과 유료 인스턴스: 종료 코드가 0이거나, 4이면서 돌지 않은 비교가 `sealed-materials` 하나뿐이다.
- sealed 세계를 쓰는 실행: 봉인을 주고 돌린 종료 코드가 0이다.
- 어긋난 것이 있으면 생성기를 고치고 생성기 판을 올린 뒤 처음부터 다시 돌린다. 기준을 고쳐 통과시키지 않는다.

`audit/<세계>.json`의 L1, L2, L6, L7, L8, L9는 늘 NOT RUN이고 까닭이 함께 적힌다. 모델이나 봉인이 필요하거나 다른 시험이 보는 점검이며, 이 명령의 통과에 들지 않는다.

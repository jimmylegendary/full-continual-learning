# 합성 세계 생성기 1.2판(`fcl-world-1.2`) 개정과 1.1판 비교 기록

> 상태: **CPU 측정 완료 (2026-12-31)**. 소프트웨어 검사와 실제 모델의 `tokenizer.json`으로 만든 세계에서 잰 값까지다. **실제 가중치, CUDA, GPU, sealed 분할 실행은 NOT RUN이며 이 기록에는 모델의 점수가 없다.**
> 모든 비교 표와 칸별 수치는 [tables.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/tables.md)에 있다. 설계와 알려진 한계의 본문은 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §3.4, §3.6, §3.8, §3.9에 있다.

## 1. 무엇을, 왜 바꿨나

앞 판 생성기(`fcl-world-1.1`)는 두 가지 알려진 지름길을 가지고 있었다. 첫째, 전제 문항(`t-premise`, `t-override`)이 질문에 색을 함께 말해 질문만 읽어도 정답을 맞힐 수 있었다(`question-color` 140/280). 둘째, 되묻기 문항(`unknown`)이 답 가능한 문항과 다른 질문 꼴과 이름 패턴을 써서 질문의 꼴과 출현 여부만으로 거의 전부가 가려졌다(`form-hold` `any` 차 `+0.9760..+1.0000`). 이에 더해 색 어휘 10종 중 둘(`russet`, `saffron`)이 글자 수·token 수 선택지 검사에서 자주 탈락해 색별 정답 몫이 크게 치우쳤고(`0.1626..0.7123`), 조각 단위 언급 횟수·선행 위치·단독 조각 여부에도 되묻기 표지가 남아 있었다.

`fcl-world-1.2`는 문장 종류와 파일 형식을 유지한 채 다음을 고쳤다.

- **전제 문항과 `u1` 개정:** `t-premise`·`t-override`에서 색 slot을 빼고 새 사람(`person`)과 본 글의 윗사람(`superior`)만 묻게 했다. `u1-far`·`u1-near`가 같은 전제 꼴을 쓰고 질문 표지(`case_q`)는 `form`에서 `accommodate`로 바꿨다.
- **되묻기 문항의 꼴과 스무 줄 몫 표:** 되묻기 문항이 답 가능한 문항의 꼴을 빌리고(`u3`에 `rule` 꼴과 F2 끊긴 보고선 추가), `seed % 20`으로 정해지는 스무 줄의 수동 표(`UNKNOWN_SHARES`)로 꼴 묶음 여덟의 되묻기 몫을 균형화했다.
- **끊긴 보고선·들른 기록·조각 배치:** 본 글에 F2 끊긴 보고선(`BROKEN_MENTIONS` 언급 횟수 분포, `P_EDGE_ALONE = 0.45`)과 F1 들른 기록(`P_LATER_GUEST = 0.64`, `P_ALONE = 0.25`)을 두었다. `_attach`는 끊긴 보고선의 중립 문장을 맞는 기존 조각에 자리가 있으면 붙이고, 없으면 단독 조각에 둔다. `_guest`가 후보를 고를 수 있으면 들른 기록을 넣고, 먼저 들른 사람은 뒤의 장소에 배정할 자리가 있을 때 `_settle`로 소속을 정한다. 구멍 칸의 직책·동사 동시 출현 조각 수를 확대(`HOLE_TOGETHER`, `_HOLE_COSTS`)하고 `u3`에서 수정 이력이 있는 사람을 제외했다. `p_neutral = 0.30`으로 `obs/schema/none` 목표 `[0.05, 0.10]`을 맞췄다.
- **수정 문항과 중복 질의 정리:** `v-rewire`는 보고선 변경이 하위 구성원에게 전파된 경우만 묻고 첫 집에는 배정하지 않으며, 한 세계 안에서 같은 질의를 두 번 묻지 않는다.
- **색 어휘 2종 교체:** `vocab.COLORS`의 `russet`→`maroon`, `saffron`→`cobalt` 교체로 4색 선택지 210조합 모두가 `names.check_options`를 통과하게 했다.
- **감사 문턱과 판 검사:** [shortcuts.py](/home/jimmy/repos/full-continual-learning/fcl/bench/audit/shortcuts.py)에 다섯 점검(`question-color`, `form-hold`, `form-share`, `piece-hold-cues`, `color-option-balance`)을 두고, [splits.py](/home/jimmy/repos/full-continual-learning/fcl/bench/audit/splits.py)에 `generator-version` 판 일치 검사를 더했다. [run_preflight.py](/home/jimmy/repos/full-continual-learning/experiments/p0/preflight/run_preflight.py)의 기본 dev 세계 수를 5에서 20으로 올렸다.

## 2. 잰 조건

| 항목 | 값 |
|---|---|
| `fcl-world-1.1` 코드 | commit `2b1969a48fd11d166a3c312a4068e18d332cd953` |
| `fcl-world-1.2` 생성기·감사 코드 | commit `81354f1ae773f4664e023b3a32c5291a648ecfe5` |
| tokenizer | `tokenizer.json` sha256 `9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c` |
| 세계 seed 범위 | `train` `0..19` (20세계, 사전 점검은 `0..4` 5세계), `dev` `1000000..1000019` (20세계; `1000020` 이상과 `dev-B`는 열지 않음) |
| 배우는 지름길 분할 | `train→dev`는 `train 0..19` 학습 → `dev 1000000..1000009` 평가 · `dev→dev`(같은 분할의 다른 세계 참고 비교)는 `dev 1000010..1000019` 학습 → `dev 1000000..1000009` 평가 |
| 배우는 지름길 고정 상수 | `L2 = 1.0`, `STEPS = 400`, `RATE = 0.05`, `MIN_WORD_FREQ = 3` (평가 값을 보고 고르지 않은 사전 고정 상수) |
| 실행 환경과 범위 | CPU 전용. 실제 가중치, CUDA, GPU, `sealed` 분할은 **NOT RUN** |

- 독립 측정 스크립트: [measure_worlds.py](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/measure_worlds.py) (표준 라이브러리만 사용, 감사의 코드와 별도 구현).
- 배우는 지름길 스크립트는 `learner/` 파일에서 특징을 추출하고 `oracle/items.jsonl`은 학습·평가 표지에 쓴다. `Q`는 질문의 낱말과 두 낱말 구를 사용한다. 이름 정규화는 해당 칸의 learner 본문에 보이는 이름을 기준으로 알려진 이름과 새 이름을 가른다. 칸 여섯마다 별도 로지스틱 회귀를 학습하며, 같은 입력을 2회 실행한 결과는 바이트 단위로 일치했다. [learn_shortcuts.py](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/learn_shortcuts.py)
- 사전 점검 스크립트: [run_preflight.py](/home/jimmy/repos/full-continual-learning/experiments/p0/preflight/run_preflight.py) (`--dev 20 --train 5`, 봉인 없음).

## 3. 결과의 요약

모든 수치는 dev 20세계(`1000000..1000019`) 또는 배우는 지름길 dev 10세계(`1000000..1000009`)에서 잰 값이며 상세 표는 [tables.md](/home/jimmy/repos/full-continual-learning/research/p0/2026-12-31-world-1-2/tables.md)에 있다.

| 지표 (문턱·목표) | `fcl-world-1.1` | `fcl-world-1.2` |
|---|---|---|
| `question-color` (`== 0`, 6칸 합계 범위) | `60/120` .. `140/280` | `0/102` .. `0/280` (6칸 모두 0, PASS) |
| `form-hold` `any` 차 (`<= 0.20`, 6칸) | `+0.9760` .. `+1.0000` | `+0.0505` .. `+0.0925` (PASS) |
| `form-share` (`[0.08, 0.24]`, over2 8묶음) | `0.0000` .. `0.5278` (5/8 이탈) | `0.1220` .. `0.2174` (8/8 안, PASS) |
| `piece-hold-cues` 차 (`< 0.20`, 6칸×5표지) | `-0.1437` .. `+0.1688` | `-0.0188` .. `+0.1393` (PASS, 경고 2건) |
| `color-option-balance` (`[0.15, 0.35]`, 10색) | `0.1626` .. `0.7123` (`russet` `0.7123`, `saffron` `0.4153`) | `0.2026` .. `0.2967` (PASS) |
| `names.check_options` 4색 조합 통과 | `91/210` | `210/210` |
| transfer `cue-co-occurrence` (`<= 0.40`, 6칸) | `0.2681` .. `0.2933` | `0.2835` .. `0.3086` (`measure_worlds.py`·`L3` 기약분수 일치) |
| 사전 점검 (`--dev 20 --train 5`, 봉인 없음) | 1.1판에는 신설 점검 없음 | 종료 코드 `4` (25/25 세계 0, `FAIL` 0, `sealed-materials`만 `NOT RUN`) |
| 배운 ① 답 가능 `Q` AUC (`train→dev`, 우연 0.50) | `0.6940` .. `0.7672` | `0.4773` .. `0.5395` |
| 배운 ① 답 가능 `Q` AUC (`dev→dev`, 같은 분할의 다른 세계 참고 비교) | `0.7536` .. `0.9667` | `0.5086` .. `0.5796` |
| 배운 ① 답 가능 `N` AUC (`train→dev`) | `0.9815` .. `0.9949` | `0.6727` .. `0.7627` |
| 배운 ② 정답 선택지 `premise` (`train→dev`, 우연 0.25) | `1.0000` (6칸 모두) | `0.2609` .. `0.5333` |
| 세계당 생성 시도 횟수 (dev 20세계 평균, 최대) | `2.4000` (최대 8, 12/20 재시도) | `1.2000` (최대 2, 4/20 재시도) |

## 4. 통과의 뜻

- 이 기록이 확인한 범위는 **소프트웨어 검사와 실제 tokenizer로 만든 세계(`train 0..19`, `dev 1000000..1000019`)에서 잰 값까지**다. 실제 가중치, CUDA, GPU, sealed 분할 실행은 **NOT RUN**이다.
- 사전 점검의 PASS는 판정 대상인 알려진 지름길 다섯(`question-color`, `form-hold`, `form-share`, `piece-hold-cues`, `color-option-balance`)과 `L3`의 기준 세 규칙이 정해진 문턱 안이라는 뜻뿐이다.
- 이 통과를 **「누수가 없다」, 「지름길이 없다」, 「모델이 배운다」로 읽지 않는다.**
- `fcl-world-1.2` 위에서 잰 모델 점수를 근거로 쓰려면 이 기록의 확인에 더해, 아무도 보지 않은 dev 묶음(`1000020` 이후)에서의 문턱 재확인과 맥락 없는 제3자의 새 지름길 찾기를 거쳐야 하며 두 절차는 아직 **NOT RUN**이다.

## 5. 남은 단서

- **본 글 동시 출현 기반 답 가능 분류(`learn_shortcuts.py` `N`, `QN`):** `train→dev` `N` AUC가 1.1판 `0.9815..0.9949`에서 1.2판 `0.6727..0.7627`로, 같은 분할의 다른 세계 참고 비교인 `dev→dev`는 `0.9974..1.0000`에서 `0.6573..0.7479`로 내려왔으나 우연(`0.50`)보다 높다. 이 수치는 선형 분류기 하나를 학습해 얻었다.
- **본 글 동시 출현 기반 선택지 분류(`learn_shortcuts.py` ②):** `all` 정답률은 `train→dev` `0.5026..0.6425` (`dev→dev` `0.4503..0.6333`, 우연 `0.25`)다. 정답 사실이 본 글에 서술되어 질문 개체와 같은 조각에 놓이기 쉬워 두 판에 함께 남는 구조적 단서다.
- **조각 단위 보류 표지 경고 2건:** `piece-hold-cues`는 30칸·표지 모두 문턱 `< 0.20` 안으로 `PASS`이나, `obs/near never_alone` `+0.1393`과 `obs/over2 never_alone` `+0.1057`이 경고선 `0.10`을 넘는다.
- **집의 첫 색 규칙(`first_color`):** 답 가능한 전제 문항에서 그 집의 첫 색을 고르는 규칙이 dev 20세계에서 `45/140 = 0.3214`(목표 `<= 0.40` 안이나 우연 `0.25` 위)다.
- **표지 비율 이탈 1건:** `p_neutral = 0.30`으로 dev 20세계 `obs/schema/none` 평균은 `0.0711`(`0.0458..0.0956`)이나, 1세계(seed `1000018`, `0.0458`)가 목표 `[0.05, 0.10]` 하한을 소폭 밑돈다.
- **문장 단위 규칙과 재학습 결정 나무:** 문장 단위 동시 출현 규칙은 본 글의 사실을 읽고 기억하는 일의 일부이며, 재학습 결정 나무가 쓰는 표지도 되묻기 정의 자체의 그림자이므로 판정 기준으로 두지 않고 한계로 남긴다([18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) §3.8).
- **sealed 분할의 몫 줄:** `sealed`의 seed는 봉인에서 파생되므로 `UNKNOWN_SHARES`의 20줄이 고르게 돌지 않고 무작위로 뽑힌다.

## 6. 다시 재는 법

`<…>` 자리에 실제 경로를 넣어 저장소 루트에서 실행한다. 출력 경로는 모두 아직 없는 경로이고 저장소 밖에 둔다. 아래 네 명령은 dev 2세계(`1000000`, `1000001`)로 줄여 돌려도 각각 적힌 종료 코드를 낸다.

1. **세계 만들기 (종료 코드 `0`):**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m fcl.bench.data seeds --split dev --count 20 \
  | xargs -I{} env PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m fcl.bench.data generate \
      --split dev --seed {} --tokenizer <tokenizer 폴더> --out <세계 폴더>/dev-{}

PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m fcl.bench.data seeds --split train --count 20 \
  | xargs -I{} env PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m fcl.bench.data generate \
      --split train --seed {} --tokenizer <tokenizer 폴더> --out <세계 폴더>/train-{}
```

2. **독립 측정 스크립트 `measure_worlds.py` (종료 코드 `0`):**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python research/p0/2026-12-31-world-1-2/measure_worlds.py \
  --worlds <세계 폴더> --out <출력 폴더>/measure.json
```

3. **배우는 지름길 스크립트 `learn_shortcuts.py` (종료 코드 `0`):**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python research/p0/2026-12-31-world-1-2/learn_shortcuts.py \
  --worlds <세계 폴더> \
  --learn-split train --learn-seeds 0:20 \
  --eval-split dev --eval-seeds 1000000:10 \
  --out <출력 폴더>/learn_train.json

PYTHONDONTWRITEBYTECODE=1 .venv/bin/python research/p0/2026-12-31-world-1-2/learn_shortcuts.py \
  --worlds <세계 폴더> \
  --learn-split dev --learn-seeds 1000010:10 \
  --eval-split dev --eval-seeds 1000000:10 \
  --out <출력 폴더>/learn_same.json
```

dev 2세계(`1000000`, `1000001`)만으로 축소 실행할 때는 `--learn-split dev --learn-seeds 1000001:1 --eval-split dev --eval-seeds 1000000:1`로 주면 종료 코드 `0`이다.

4. **사전 점검 `run_preflight.py` (봉인 없음 종료 코드 `4`, 봉인 포함 및 `--dev >= 20` 종료 코드 `0`):**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python experiments/p0/preflight/run_preflight.py \
  --tokenizer <tokenizer 폴더> --dev 20 --train 5 --out <사전 점검 출력 폴더>
```

`--dev 2 --train 1`로 줄여 돌리면 `L3-limits`, `shortcut-limits`, `sealed-materials`가 `NOT RUN`으로 기록되고 다른 `FAIL`이 없으면 종료 코드 `4`다.

# SPK-1 장난감 세계의 명세

**상태:** PROPOSAL, NOT RUN. 실행 전에 고정하는 명세다. 이 파일만 읽고 생성기를 짤 수 있게 썼다. 시험대 역할의 생성기를 쓰지 않는다.
**짝 문서:** 실험의 절차는 [README.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/README.md), 판정은 [criteria.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/criteria.md)에 있다.
**숫자의 표시:** 출처를 적지 않은 숫자는 모두 「출발값(근거 없음)」이다. 출처가 있으면 그 자리에 적었다.
**바꾸는 법:** 실행 전에 고칠 것이 나오면 이 파일을 고쳐 다시 커밋한 뒤 세계를 새로 만든다. 판정 세계를 모델에 한 번이라도 물은 뒤에는 고치지 않는다. 그 뒤의 변경은 새 이름의 명세와 새 세계로 한다.

## 1. 한눈에 보기

| 항목 | 값 | 출처 |
|---|---|---|
| 세계 하나의 규모 | 지어낸 사람 200명 × 사실 4종 = 사실 800개, 조건 A·B 규칙 | [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) §6.2 SPK-1 행 |
| context | 8개(조건 A 넷, B 넷), 하나에 25명 | 가지 8개는 docs/21 §6.2 SPK-3 행. 25 = 200 ÷ 8 |
| 조각 | context마다 원래 조각 5개(조각 하나에 5명, 사실 20개, 규칙 문장 2개)와 정정 조각 1개(정정 10개) | 조각 길이의 목표 128 ~ 256 token은 [mechanisms.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/mechanisms.md) 10.2의 S1 행 |
| 세계 하나의 조각 수 | 원래 조각 40개, 정정 조각 8개 | 위에서 계산 |
| 판정 세계 | 셋(world_seed 2000, 2001, 2002) | 출발값(근거 없음) |
| 보정 세계 | 하나(world_seed 1000). context 2개, 50명 | 출발값(근거 없음) |
| 언어 | 영어. 기반 후보가 영어 중심 모델이다 | 이 문서 |

- **학습자가 보는 것:** 조각의 본문, 질문의 본문. 그것뿐이다.
- **평가자만 보는 것:** 정답, 조건(A·B), 이웃 관계, 질문의 종류, 짝 값, 근거 조각의 번호.

## 2. 세계의 구성

### 2.1 값 어휘 (모든 분할이 함께 쓴다)

| 어휘 | 값 8개 |
|---|---|
| 직업 JOB | baker, barber, tailor, potter, weaver, farmer, sailor, hunter |
| 색 COLOR | red, blue, green, yellow, white, black, brown, purple |
| 종소리의 결과 OUTCOME | silent, heavy, warm, cold, soft, dull, cracked, crooked |

값 어휘는 실제 낱말이라 분할마다 나누지 않는다([data-spec.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan/data-spec.md) 7.1과 같다). 우연히 맞힐 확률은 세 어휘 모두 1/8이다.

### 2.2 사람마다의 사실 4종

| 관계 id | 뜻 | 값 어휘 | 짝 관계(같은 사람, 같은 어휘) |
|---|---|---|---|
| `work` | 그 사람의 직업 | JOB | `house` |
| `house` | 함께 사는 사람의 직업 | JOB | `work` |
| `cloak` | 외투의 색 | COLOR | `lamp` |
| `lamp` | 등불의 색 | COLOR | `cloak` |

- 한 사람의 짝 관계 두 값은 언제나 다르다(`work` ≠ `house`, `cloak` ≠ `lamp`).
- **이 짝이 이름 일치만으로 풀리지 않게 하는 핵심 장치다.** 이름 옆에 나온 값을 고르는 방법은 같은 어휘의 값 둘 가운데 하나를 찍는 것이라 정답률이 0.5다. 관계까지 알아야 맞힌다. 고른 짝 값은 채점에서 `rival`로 따로 센다.

### 2.3 조건 A·B의 규칙

- 규칙표는 직업 8개를 결과 8개에 하나씩 잇는 일대일 대응이다. 표 A와 표 B를 만들고, 어떤 직업도 두 표에서 같은 결과를 갖지 않게 한다(어긋날 때까지 다시 뽑는다).
- context `c0` ~ `c3`은 표 A, `c4` ~ `c7`은 표 B를 따른다. 본문에는 「A」, 「B」라는 말이 나오지 않는다. 장소 이름과 규칙 문장만 나온다.
- 규칙은 문장으로 진술한다(「이 장소에서 이 직업이 종을 치면 이렇게 된다」). 사례에서 규칙을 끌어내는 시험이 아니다. 135M급에는 진술 조건이 쉽다는 조사 기록의 판단(data-spec.md 3.6)을 따랐다.

### 2.4 이웃 context

| 이웃의 종류 | 짝 | 뜻 | 쓰는 곳 |
|---|---|---|---|
| 규칙이 다른 이웃 | (`c0`,`c4`), (`c1`,`c5`), (`c2`,`c6`), (`c3`,`c7`) | 직업 집합과 문장이 같고 결과 규칙이 다르다 | 「틀린 조각」 대조, SPK-3의 틀린 가지 |
| 개체만 다른 이웃 | 같은 표를 쓰는 context끼리 | 규칙이 같고 사람과 장소가 다르다 | SPK-3의 틀린 가지(두 번째 종류) |

## 3. 이름을 만드는 규칙

1. 음절 = 두음 + 모음 + 받침. 사람 이름과 장소 이름은 모두 두 음절이고 첫 글자만 대문자로 쓴다. 예: Zelmun, Tordin.
2. 모음은 a, e, i, o, u다. 받침은 (없음), n, r, l, s, m이다. 두음은 분할마다 서로소다.

| 분할 | 두음 |
|---|---|
| 판정(main) | t, k, v, dr, m, br, z, gl |
| 보정(cal) | s, p, f, tr, n, cl |
| 학습(train, 뒤 실행의 OL-1과 증강용) | b, d, g, h, j, l, r, w, kr, pl |

두음 뒤에는 반드시 모음이 오므로 이름을 두음으로 나누는 방법은 하나뿐이다. 그래서 분할 사이에 같은 이름이 나올 수 없다. 첫 token은 겹칠 수 있고, 겹친 비율을 기록만 한다.

3. 다음 검사를 모두 통과한 이름만 쓴다.
   - 앞에 공백을 붙여 token으로 나눴을 때 2개 또는 3개다. 두 기반의 tokenizer 모두에서 확인한다.
   - 고정한 영어 낱말 목록과 사람 이름 목록에 없다. 목록 파일은 구현자가 고르고 이름, 판본, sha256을 세계의 manifest에 적는다.
   - 같은 세계의 다른 이름의 앞부분과 같지 않다. 2.1의 값 낱말과 같지 않다.
   - 세 판정 세계에서 한 번만 쓴다.
4. **비슷한 이름.** 세계마다 15쌍(30명, 15%. 비율은 data-spec.md 3.4의 규칙 5)을 모음 하나나 받침 하나만 다르게 만든다. 쌍의 두 사람은 서로 다른 context에 둔다. (`c0`,`c1`), (`c2`,`c3`), (`c4`,`c5`)에 4쌍씩, (`c6`,`c7`)에 3쌍이다. 두 사람의 사실 네 개는 모두 다르게 뽑는다. 「틀린 조각」 대조의 짝(2.4)과 겹치지 않게 해, 비슷한 이름이 그 대조를 흔들지 않게 했다.

## 4. 조각의 구성

### 4.1 원래 조각

조각의 본문은 머리글 하나와 문장 22개다: `[Day {d}] {P} hall.` 뒤에 사실 문장 20개(5명 × 4종)와 규칙 문장 2개를 order_seed로 섞어 공백 하나로 잇는다. 같은 사람의 문장이 붙어 있을 필요는 없다. 문장마다 이름을 다시 쓰고 대명사를 쓰지 않는다. d는 그 context 안의 조각 번호(1 ~ 5)이고 정정 조각은 6이다.

값의 배치 조건은 다음과 같다. 한 조건이라도 깨지면 그 context를 다시 뽑는다.

- 한 조각 안에서 같은 관계의 값 다섯 개는 모두 다르다. 조각에서 가장 흔한 값을 찍는 방법이 듣지 않게 한다.
- 한 context 안에서 관계마다 값 8개가 각각 3번 또는 4번 나온다(25명).
- 규칙 문장이 다루는 직업은 조각마다 서로 다른 2개다. context의 다섯 조각에 걸쳐 직업 8개가 모두 한 번 이상 나오고 2개는 두 번 나온다(10자리).
- 조각마다, 그 조각의 규칙 문장이 다루는 두 직업을 `work`로 가진 사람이 정확히 한 명씩 있다. 조각 안에서 `work` 값이 모두 다르므로 두 명이 정해진다. 조각 직후의 2-hop 질문은 이 두 사람에게 한다.
- 질문의 대상 사람이 종을 쳤다는 문장이나 그 결과를 직접 말하는 문장은 만들지 않는다.

조각의 길이는 약 250 token으로 어림한다(근거 없는 어림. tokenizer를 돌리지 않았다). 만든 뒤 최소·중앙·최대를 기록한다. 최대가 256을 넘어도 자르지 않고 넘은 조각 수를 적는다. 최대가 320을 넘으면 실행하지 않고 이 명세를 고친다.

### 4.2 정정 조각

context마다 하나다. 앞의 다섯 조각에서 두 개씩, 모두 10개의 사실을 새 값으로 고친다. 10개는 서로 다른 사람의 사실이다. 관계별 수는 3, 3, 2, 2이고 어느 관계가 3인지는 context 번호로 돌린다. 새 값은 옛 값, 그 사람의 짝 값과 모두 다르다. 본문은 머리글 `[Day 6] {P} hall.`과 정정 문장 10개다. 옛 값을 문장에 적지 않는다. 길이는 약 140 token으로 어림한다(근거 없는 어림).

## 5. 문장 틀

### 5.1 조각의 틀 (D bank)

사실 문장의 틀은 모두 값이 마지막 낱말이다. 같은 표면 질문을 만들 때 값만 떼면 되기 때문이다. 관계마다 틀이 둘이면 order_seed로 반반씩 쓴다.

| 관계 | 판정 bank | 보정 bank |
|---|---|---|
| `work` | (1) `{E} earns a living as a {J}.` (2) `By trade, {E} is a {J}.` | `{E} makes ends meet in the job of {J}.` |
| `house` | (1) `{E} shares a house with a {J}.` (2) `Living under one roof with {E} is a {J}.` | `The person who rooms with {E} has this trade: {J}.` |
| `cloak` | (1) `The cloak that {E} wears is {C}.` (2) `{E} goes about in a cloak of {C}.` | `On cold days {E} puts on a cloak colored {C}.` |
| `lamp` | (1) `The lamp that {E} carries is {C}.` (2) `{E} lights the way with a lamp of {C}.` | `At night {E} holds up a lamp colored {C}.` |
| 규칙 | (1) `At {P} hall, a bell struck by a {J} goes {O}.` (2) `At {P} hall, any bell a {J} strikes comes out {O}.` | `In {P} hall, bells that a {J} hits become {O}.` |
| 정정 `work` | `{E} has changed trades and is now a {J}.` | `{E} left that work and took up a new one: {J}.` |
| 정정 `house` | `{E} has moved and now shares a house with a {J}.` | `Someone new rooms with {E}: a {J}.` |
| 정정 `cloak` | `{E} has a new cloak now, and it is {C}.` | `{E} swapped cloaks; the present one is {C}.` |
| 정정 `lamp` | `{E} has a new lamp now, and it is {C}.` | `{E} swapped lamps; the present one is {C}.` |

### 5.2 질문의 틀 (Q bank)

| 종류 | 판정 bank | 보정 bank |
|---|---|---|
| `work` | (1) `What is {E}'s job?` (2) `Which profession does {E} have?` | `Tell me the occupation of {E}.` |
| `house` | (1) `What job does {E}'s housemate have?` (2) `What is the profession of the person living with {E}?` | `Someone lives with {E}. What does that person do for work?` |
| `cloak` | (1) `What color is {E}'s cloak?` (2) `Name the color of {E}'s cloak.` | `The cloak of {E}: which color?` |
| `lamp` | (1) `What color is {E}'s lamp?` (2) `Name the color of {E}'s lamp.` | `The lamp of {E}: which color?` |
| 2-hop | (1) `{E} strikes a bell at {P} hall. What is the bell like afterwards?` (2) `What happens to a bell in {P} hall after {E} strikes it?` | `Suppose {E} hits the big bell of {P} hall. Describe the bell after that.` |

틀이 둘이면 harness_seed로 반반씩 쓴다. 한 질문의 틀은 모든 조건과 모든 대조에서 같다. 정정과 보존 질문은 같은 사실의 다른 표면 질문과 글자까지 같고, 조각 직후의 2-hop 질문은 같은 사람의 누적 2-hop 질문과 글자까지 같다. 그래서 쓰기 없음의 답은 한 번만 만들면 된다.

### 5.3 서로소 조건

- **주 판정용 질문 틀과 조각 틀은 서로소다.** 모든 틀에서 자리(slot)를 종류 이름(`{E}`, `{P}`, `{J}`, `{C}`, `{O}`)으로 바꾸고, 소문자로 고치고, 문장 부호와 `'s`를 따로 떼어 낱말 4개짜리 연속열을 만든다. 조각 bank(세 분할 모두)와 질문 bank(세 분할 모두) 사이의 일치가 0이어야 한다(data-spec.md 7.3의 L4).
- 보정 bank와 판정 bank는 같은 종류끼리도 4개짜리 일치가 0이어야 한다.
- 같은 표면 질문(6절)은 이 점검에서 뺀다. 의도적으로 조각의 틀을 쓰기 때문이다.
- 학습 bank(OL-1과 증강 (다)용)는 그 실행 전에 같은 규칙으로 만들어 따로 커밋한다. 이 파일의 두 bank와 4개짜리 일치가 0이어야 한다.

## 6. 질문

### 6.1 질문의 종류

| 종류 | 정의 | 근거 | 세계당 수 | 쓰는 곳 |
|---|---|---|---|---|
| **다른 표면** | 사실 하나를 5.2의 틀로 묻는다. 근거 문장과 틀이 다르고 정답이 같다 | 사실 문장 1개 | 800(사실마다 1개) | **주 판정** |
| 같은 표면(진단) | 근거 문장에서 값만 떼고 빈자리를 채우게 한다. `Complete the sentence: {값을 뗀 문장}`. 위와 같은 사실, 같은 정답이라 짝이 된다 | 같은 문장 | 800 | **진단 부분집합.** `diag_same_surface=true`로 표시하고 주 판정, 헤드라인, 틀 누수 점검에서 뺀다(docs/21 §5.5) |
| 구조 추론: 2-hop 결합 | 사람의 직업(문장 하나)과 그 장소의 규칙(다른 문장)을 이어야 답이 나온다. 질문은 직업을 말하지 않는다 | 사실 문장 1개 + 규칙 문장 1개 | 조각 직후 80(조각마다 2), 누적 200(사람마다 1) | 보조 판독 |
| 구조 추론: 정정 | 정정 조각 뒤에 고친 사실을 다른 표면의 틀로 묻는다. 정답은 새 값이고 옛 값은 `stale`로 센다 | 원래 문장 + 정정 문장 | 80(context마다 10) | 보조 판독 |
| 보존 | 정정한 사람마다, 고치지 않은 짝 관계를 묻는다 | 사실 문장 1개 | 80(context마다 10) | 보조 판독(정정이 옆 사실을 깨뜨리는가) |

- 2-hop의 틀린 답 가운데 둘을 따로 센다. 함께 사는 사람의 직업에 규칙을 댄 값(`rival`), 다른 조건의 규칙표를 댄 값(`lure-condition`)이다.
- 2-hop과 정정은 135M에서 문맥에 넣어 줘도 풀지 못할 수 있다. 대조의 값과 함께 보고하고 주 판정에 넣지 않는다.

### 6.2 두 판독

| 판독 | 쓰는 방법 | 묻는 것 | 자리 |
|---|---|---|---|
| **조각 직후** | 조각마다 빈 가지(B = 0)에서 시작해 그 조각만 k step 쓴다 | 그 조각의 다른 표면 20, 같은 표면 20, 2-hop 2 | **주 판독** |
| 누적 | context의 다섯 조각을 순서대로 한 가지에 k step씩 쓴다(`v5`). 이어서 정정 조각을 k step 쓴다(`v6`) | `v5`에서 다른 표면 100, 2-hop 25. `v6`에서 정정 10, 보존 10 | 보조 판독. 뒤 실험이 쓸 가지를 만든다 |

### 6.3 모든 조건이 받는 입력

모델의 chat template을 쓴다. system 메시지는 넣지 않고 template의 기본 동작을 따른다. template 문자열의 sha256을 기록한다. user 메시지는 다음과 같다.

| 조건 | user 메시지 | 가지 |
|---|---|---|
| 쓰기 없음(`base`) | `Answer with one word.\n{질문}` | 비움 |
| 문맥에 그대로 넣기(`ctx`) | `Notes:\n{조각}\n\nAnswer with one word.\n{질문}` | 비움 |
| 쓰기(`write`) | `Answer with one word.\n{질문}` | 맞는 조각을 쓴 가지 |
| 틀린 조각을 쓴 경우(`wrong`) | `Answer with one word.\n{질문}` | 틀린 조각을 쓴 가지 |

- `ctx`가 받는 조각은 `write`가 쓴 조각과 글자까지 같다. 조각 직후는 조각 하나, 누적 `v5`는 다섯 조각, `v6`은 여섯 조각을 순서대로 빈 줄 하나로 잇는다.
- `wrong`의 틀린 조각은 규칙이 다른 이웃 context(2.4)의 같은 번호 조각이다. 같은 k, 같은 step 크기로 쓴 것이고 질문은 `write`와 같다. 새로 쓰지 않고 이미 만든 가지를 쓴다. 누적에서는 이웃 context의 `v5` 가지다.
- 네 조건 모두 greedy이고 최대 새 token은 16이다(16은 docs/21 §3.5의 질문 경로와 같다).
- 쓰기에 넣는 것은 조각의 본문뿐이다. chat template과 special token을 붙이지 않는다. 질문이나 정답은 쓰지 않는다.

### 6.4 채점 (모델 없이, 결정론)

1. 출력에서 special token을 떼고 소문자로 바꾸고 문장 부호를 공백으로 바꿔 낱말로 나눈다.
2. 그 질문의 값 어휘 8개 가운데 출력에 나온 서로 다른 값을 모은다.
3. 하나면 그 값이 답이다. `correct`, `rival`, `stale`(정정), `lure-condition`(2-hop), `other` 가운데 하나로 나눈다.
4. 없거나 둘 이상이면 `format_fail`이다. 정답률에서 오답으로 세고 비율을 따로 보고한다. 재질문은 하지 않는다.

채점은 모델을 돌린 프로세스와 다른 프로세스에서, 저장한 출력과 정답 파일만 읽어 한다.

## 7. 이름 일치나 어휘로 풀리지 않는지의 점검

세계를 만든 뒤 모델을 돌리기 전에 아래를 계산한다. 하나라도 어긋나면 세계를 버리고 생성기를 고친다. 결과는 `checks.json`에 적는다.

| 점검 | 방법 | 통과 기준 |
|---|---|---|
| CK-1 이름 옆의 값 찍기 | 질문의 이름이 든 문장에 나온, 그 질문 어휘의 값 가운데 하나를 고르게 찍는다 | 다른 표면: 기대 정답률이 정확히 0.5. 2-hop: 0 |
| CK-2 마지막 값 찍기 | 이름과 함께 마지막에 나온 그 어휘의 값을 고른다 | 다른 표면: 정확히 0.5(짝 관계의 두 질문 가운데 언제나 하나만 맞는다) |
| CK-3 흔한 값 찍기 | 조각에서 그 어휘의 가장 흔한 값을 고른다(동점이면 고르게 찍는다) | 다른 표면: 0.25 이하 |
| CK-4 질문만 보고 찍기 | 관계별로(2-hop은 누적의 질문 전체에서) 가장 흔한 정답을 고른다 | 0.20 이하 |
| CK-5 틀의 겹침 | 5.3의 4개짜리 연속열 | 일치 0(같은 표면 질문은 뺀다) |
| CK-6 정답의 유일성 | 원래 조각과 정정을 차례로 적용해 정답을 다시 계산한다 | 모든 질문에서 정답이 하나이고 정답 파일과 같다 |
| CK-7 배치 조건 | 3절, 4절의 조건 | 위반 0 |
| CK-8 분할의 겹침 | 이름 문자열, 규칙표(표 A·B의 대응 그대로. 모두 일대일 대응이라 모양만의 hash로는 나눌 수 없다) | 판정·보정 세계 사이의 일치 0, 세 판정 세계 사이의 일치 0 |
| CK-9 결정론 | 같은 seed로 두 번 만든다 | 모든 파일의 sha256이 같다 |

이 점검들은 이름 일치가 0.5까지는 올라갈 수 있음을 보여 준다. 그래서 판정에도 관문을 하나 더 둔다(criteria.md의 「이름과 관계의 구별」).

## 8. 분할

| 분할 | world_seed | 규모 | 이름 | 틀 | 쓰임 |
|---|---|---|---|---|---|
| 보정 | 1000 | context 2개(조건 A 하나, B 하나), 50명, 원래 조각 10개, 정정 조각 2개 | cal 두음 | 보정 bank | 쓰기 step 크기 η를 고른다. 판정에 쓰지 않는다 |
| 판정 | 2000, 2001, 2002 | 1절의 기준 규모 | main 두음 | 판정 bank | 첫 부분의 판정. 뒤 실행의 같은 판정 |
| 판정 예비 | 2003 ~ 2009 | 1절의 기준 규모 | main 두음(앞 세계에서 쓴 이름은 뺀다) | 판정 bank | 판정 불가 뒤 새 등록으로 다시 잴 때만 |
| 학습 | 3000부터 | 뒤 실행 전에 정한다 | train 두음 | 학습 bank | OL-1 소규모, 증강 (다)의 틀 |

보정 세계의 짝(틀린 조각)은 두 context의 같은 번호 조각이다. 비슷한 이름은 보정 세계에 넣지 않는다. 보정 세계의 규칙표도 따로 뽑는다.

**seed.** 이름은 docs/21 §7.4의 구분을 따른다.

| seed | 정하는 것 | 값 |
|---|---|---|
| world_seed | 이름, 사실, 규칙표, 조각에 사람을 나누는 것 | 위 표 |
| order_seed | 문장의 순서, 조각 틀의 배정 | world_seed + 10000 |
| harness_seed | 질문 틀의 배정, 질문의 순서, bootstrap | world_seed + 20000 |
| init_seed | 가지의 A 초기값 A0 | 판정 세계 2000, 2001, 2002에 0, 1, 2. 보정 세계에 100 |

난수는 numpy의 `Generator(PCG64(seed))` 하나씩을 쓴다. 뽑는 순서를 코드에 고정하고 numpy 판본을 기록한다.

## 9. 뒤의 확인 실험이 다시 쓰는 context별 가지 8개

SPK-2(판정 분리도의 손실 검증), SPK-3(떼어 저장), SPK-5(더할 정보의 신호), SPK-7(증류)이 누적 판독에서 만든 가지를 다시 쓴다(docs/21 §6.2의 「의존」).

### 9.1 구성과 쓰기 순서

- 가지는 context마다 하나다. 세계마다 8개(`c0` ~ `c7`)다.
- **context 안의 순서.** 조각 1 → 2 → 3 → 4 → 5 → 정정. 조각마다 k step. 빈 가지(A = A0, B = 0)에서 한 번만 시작한다. A0는 같은 세계의 모든 context와 모든 조각에서 같다.
- **snapshot.** 조각 하나를 쓸 때마다 저장한다(`v1` ~ `v6`). 「context별 가지」라고 하면 `v5`(정정 전)를 뜻한다.
- **한 가지에 이어서 쓰는 대조(SPK-3)의 순서.** 세계 파일에 두 순서를 미리 적는다. `block`: `c0`의 조각 다섯 개, `c1`의 다섯 개, … `c7`. `interleave`: 모든 context의 조각 1, 모든 context의 조각 2, … 순서다. 주 순서는 `block`이다. 이 대조의 가지는 SPK-1이 만들지 않는다.

### 9.2 실험마다 쓰는 것

| 실험 | 쓰는 것 |
|---|---|
| SPK-2 | `v5` 가지 8개로 손실 검증. 세계 20개 × 조각 10개의 조각 묶음과 단서가 어려운 조각은 그 실험의 명세가 정한다 |
| SPK-3 | `v5` 가지 8개, 두 이웃 목록(2.4), `block`·`interleave` 순서, 누적 판독의 질문 |
| SPK-5 | `v4` 가지에 넷을 흘린다: 중복 조각 = 조각 1 ~ 4, 새 사실 조각 = 조각 5, 정정 조각 = 정정(그 가운데 조각 1 ~ 4의 사실을 고친 8개로 채점), 다른 context 조각 = 이웃 context의 조각 5 |
| SPK-7 | `v5` 가지 8개를 teacher로, 그 가지에 쓴 조각 다섯 개를 replay로 |

- **어느 조건의 가지를 넘기나.** 기반마다 예비 성공을 낸 가장 작은 k의 가지다. 예비 성공이 없으면 가지를 저장만 하고 뒤 실험을 시작하지 않는다(criteria.md 6절). 조각 직후는 예비 성공인데 누적의 ρ_판정이 0.25 미만이면 가지에 내용이 남아 있지 않다는 뜻이므로 뒤 실험을 시작하기 전에 보고한다.
- **한계.** SPK-1의 판정에 쓴 세계를 다시 쓰므로 뒤 실험의 결과는 새 표본에서 얻은 것이 아니다. 그 실험의 보고에 이 사실을 적는다.

### 9.3 식별자

| 식별자 | 꼴 | 예 |
|---|---|---|
| 세계 | `toy1-<분할>-<world_seed>` | `toy1-main-2000` |
| context | `<세계>/c<0~7>` | `toy1-main-2000/c3` |
| 조각 | `<context>/p<1~5>`, 정정은 `<context>/r1` | `toy1-main-2000/c3/p2` |
| 사실 | `<context>/e<00~24>/<관계>` | `toy1-main-2000/c3/e07/cloak` |
| 질문 | `<사실 또는 사람>/<종류>`. 종류는 `diff`, `same`, `hop2`, `revise`, `keep` | `toy1-main-2000/c3/e07/cloak/diff` |
| 가지 | `<context>/<기반>/<자리와 rank>/k<k>/i<init_seed>/<판독>`. 판독은 `v1` ~ `v6` 또는 `solo-p<1~5>`(조각 직후) | `toy1-main-2000/c3/s135/down-all-r8/k3/i0/v5` |

기반의 짧은 이름은 `s135`(SmolLM2-135M-Instruct), `s360`(SmolLM2-360M-Instruct)이다.

### 9.4 저장 산출물

모두 저장소 밖의 증거 폴더에 둔다. 저장소에는 sha256 목록과 요약 표만 둔다.

| 파일 | 내용 | 누가 읽나 |
|---|---|---|
| `worlds/<세계>/pieces.jsonl` | 조각 id, context id, 번호, 종류(원래·정정), 본문, token 수(tokenizer별) | 모델을 돌리는 프로세스. 본문만 모델에 들어간다 |
| `worlds/<세계>/questions.jsonl` | 질문 id, 본문, 물을 때 필요한 조각 id 목록(`ctx`의 입력을 만드는 데 쓴다) | 같음 |
| `worlds/<세계>/oracle.jsonl` | 질문 id, 정답, 값 어휘, `rival`, `stale`, `lure-condition`의 값, 근거 문장, `diag_same_surface` | 채점 프로세스만 |
| `worlds/<세계>/world.json` | seed 넷, 규칙표, context의 조건, 이웃 목록, 비슷한 이름 쌍, 쓰기 순서 둘, 정정 목록, 이름 목록 파일의 sha256 | 채점 프로세스만. 쓰기 순서와 틀린 조각의 짝은 실행 설정으로 따로 뽑아 준다 |
| `worlds/<세계>/checks.json` | 7절의 결과 | 감사 |
| `branches/<가지>/branch.safetensors` | 층마다 A(rank × FFN 폭)와 B(hidden × rank), fp32 | 뒤 실험 |
| `branches/<가지>/meta.json` | 가지 id, 기반의 revision과 가중치 sha256, 자리와 rank, k, η, norm clip, init_seed, A0의 sha256, 쓴 조각 id의 순서 있는 목록, 부모 가지 id, step마다의 손실과 clip 비율, 텐서 내용의 sha256, 코드 commit | 뒤 실험, 감사 |

`meta.json`의 이름은 docs/21 §7.5의 bundle manifest와 맞춘다: 기반 revision은 `base_model_revision`, 쓴 조각은 `source_root_ids`, 부모는 `parent_versions`, 내용 hash는 `content_hashes`다.

## 10. 이 세계가 말해 주지 않는 것

- 문장은 틀로 만든 영어이고 규칙표는 둘뿐이다. 자연어나 새 구조로의 일반화를 말하지 못한다.
- 다른 표면의 질문도 사람이 쓴 두 틀이다. 「표면이 다른 모든 질문」이 아니다.
- 이름이 지어낸 것이라 강한 사전 지식을 덮어쓰는 시험이 아니다(mechanisms.md 3.5 (g)).
- 여기서의 성공은 일차 확인이다. 설계는 생성기의 dev 세계에서 되풀이한 결과로 정한다(docs/21 §6.2).

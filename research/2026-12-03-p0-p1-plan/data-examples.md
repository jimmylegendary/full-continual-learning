# 조사 기록: 정보 D와 과제 Q의 실제 예시 (2026-12-03)

**상태 라벨:** 이 기록은 2026-12-03의 조사 기록이다. 문헌에서 옮긴 것은 **LITERATURE**(확인 수준을 항목마다 적었다), 설계 제안은 **PROPOSAL**, 수치 어림은 **ESTIMATE**다. 구현, 학습, 실험은 없다(**NOT RUN**). 계획 문서 [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)와 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)가 이 기록의 절을 번호로 가리킨다. 색인은 [2026-12-03-p0-p1-plan.md](/home/jimmy/repos/full-continual-learning/research/2026-12-03-p0-p1-plan.md)에 있다.

작성: 2026-12-03. 상태: PROPOSAL. 이 예시는 구현 전 설계 예시이며 어떤 모델에도 실행하지 않았다(NOT RUN).

token 수는 tokenizer를 실행하지 않고 (공백으로 센 단어 수 x 1.3, 올림)으로 어림했다. 실제 token 수는 nonce 이름이 여러 token으로 쪼개져 더 크다(어림).

## 한눈에 보기

- 구조 family 2개(F1 역할-결과 규칙 세계, F2 보고선 상속 세계) x 렌더링 2종(관측 조각, 문서) x 과제 4종(recall, combine, revise, transfer)과 되묻기 문항(unknown)을 실제 문장으로 만들었다.
- 두 세계는 작게 만든 예시다(조각 15개, 11개). 실제 세계는 같은 문법으로 context 수를 늘려 만든다(분량은 data-spec.md 12절).
- 각 문항에 질문, 선택지(선택 모드), 정답, 오답 유형, 근거 표지(문장 id, 조각 id, 문서 id), 경우 표지(case_q), 135M 조건을 붙였다.
- 조각마다 evaluator 전용 정답 표지(context, schema, case, delta, 경계)가 붙는다. 학습자 view에는 텍스트와 불투명 id와 세션만 보인다.
- 관측 조각 렌더링은 규칙 문장을 주지 않는다(induced). 문서 렌더링은 규칙 문장을 준다(stated). 둘은 기본 묶음이고 렌더링 효과와 섞인다(data-spec.md 3.6).
- 이름은 모두 지어낸 것이다. 실제 세계의 이름 pool은 음절 문법으로 만들고 tokenizer 검사를 통과한 것만 쓴다(data-spec.md 3.4). 예시의 이름은 그 검사를 거치지 않았다.

## 0. 읽는 법

용어: 문장 id(S01.. 또는 T01..)는 생성기의 원자 사실이다. 조각 id(o01.., p01..)와 문서 id(d1.., e1..)는 그 문장들을 렌더링한 단위다. 같은 세계의 두 렌더링은 같은 문장 id와 같은 질문 묶음을 쓴다.

선택 모드: 질문 뒤에 선택지를 보이고 고르게 한다. 생성 모드: 선택지 없이 짧은 답을 쓰게 한다. 두 모드는 같은 질문 문장을 쓰고, 생성 모드가 헤드라인이다(data-spec.md 8.1).

프롬프트 틀(모든 arm과 층에서 같다. context 부분만 다르다):

```
[context 자리]
Question: <질문>
If the information does not say, answer exactly: not stated.
(선택 모드에서만) Options: <선택지1> | <선택지2> | <선택지3> | <선택지4> | not stated
Answer:
```

(근거: 질문 다음에 줄을 바꿔 위 틀을 붙이는 것은 설계 제안이다. 실제 틀은 dev에서 고정해 봉인한다.)

학습자 view 한 줄과 evaluator 전용 한 줄의 모양(JSON 한 줄씩, 필드 이름은 가칭):

```
learner: {"piece_id":"p_4be1c0","session":"s_17a2","seq":1,"text":"[Day 2] Vell hall. Torvane is a keeper. Kelmira is a courier."}
oracle : {"piece_id":"p_4be1c0","context":"c1","schema":"sg1","family":"F1","case":"form","delta":"new_fact","stmts":["S01","S02"],"boundary":"open","session_aligned":true}
```

piece_id는 (세계 seed, 순번)에서 만든 불투명 hash이며 순서나 context를 드러내지 않는다. seq는 세션 안의 순번이다.

## 1. 구조 family F1: 역할-결과 규칙 세계 (world 예시 ex-f1)

### 1.1 세계 요약

- 잠재 구조: context(장소)마다 규칙표 f_c: (role, verb) -> outcome. 같은 role과 verb 표면이 장소에 따라 다른 결과를 가진다.
- 규칙표 Vell: (keeper,blenk)=glowed, (keeper,zorp)=shrank, (courier,blenk)=split, (courier,zorp)=rang, 네 칸이 모두 D에 나온다.
- 규칙표 Ormic: (keeper,blenk)=sank, (keeper,zorp)=glowed, (courier,blenk)=rang, (courier,zorp)는 D에 한 번도 나오지 않는다(구멍).
- 개체: Vell의 Torvane(keeper), Kelmira(courier), Wenlo(keeper, Day 20에 courier로 바뀜), Perrik(keeper). Ormic의 Dravik(keeper), Ilvena(courier).
- 사물(nonce): drell, vosk, plink. 질문에만 나오는 새 개체: Mirando(사람), quaf(사물). 질문에만 나오는 새 장소: Vellar hall(Vell과 철자가 가까운 낯선 이름).
- 문장 S01~S17은 아래 조각 표의 '문장 id' 열이 가리킨다. S16은 Vell의 (keeper,blenk) 규칙을 glowed에서 froze로 고친다(규칙 수정). S15는 Wenlo의 role을 고친다(바인딩 수정).
- 사건 변화: Vell의 이전 규칙과 새 규칙이 모두 D에 남아 있다. 마지막 상태가 정답이다.
- 매개변수(ex-f1): form_window=3, rule_visibility=관측 induced / 문서 stated, alias_rate=0, 세션 4개(context 전환 4곳 중 3곳이 세션 안에서 일어남).

[ex-f1 관측] 관측 조각 열 (렌더링 가). 단어 수와 token 어림(단어 x 1.3, 올림)을 붙였다.

| 조각 | 세션 | 텍스트 | 단어/token어림 |
|---|---|---|---|
| o01 | s1 | [Day 2] Vell hall. Torvane is a keeper. Kelmira is a courier. | 12/16 |
| o02 | s1 | [Day 3] Vell hall. Wenlo is a keeper. | 8/11 |
| o03 | s1 | [Day 4] Vell hall. Torvane the keeper blenked the drell. The drell glowed. | 13/17 |
| o04 | s1 | [Day 5] Vell hall. Kelmira the courier zorped the plink. The plink rang. | 13/17 |
| o05 | s2 | [Day 6] Vell hall. Torvane the keeper zorped the vosk. The vosk shrank. | 13/17 |
| o06 | s2 | [Day 7] Vell hall. Kelmira the courier blenked the drell. The drell split. | 13/17 |
| o07 | s2 | [Day 8] Vell hall. Perrik is a keeper. | 8/11 |
| o08 | s2 | [Day 12] Ormic hall. Dravik is a keeper. | 8/11 |
| o09 | s3 | [Day 13] Ormic hall. Dravik the keeper blenked the drell. The drell sank. | 13/17 |
| o10 | s3 | [Day 14] Ormic hall. Dravik the keeper zorped the vosk. The vosk glowed. | 13/17 |
| o11 | s3 | [Day 15] Ormic hall. Ilvena is a courier. Ilvena the courier blenked the plink. The plink rang. | 17/23 |
| o12 | s3 | [Day 18] Vell hall. Torvane the keeper blenked the drell again. The drell glowed again. | 15/20 |
| o13 | s4 | [Day 20] Vell hall. Wenlo is now a courier, no longer a keeper. | 13/17 |
| o14 | s4 | [Day 30] Vell hall. Custom change: when a keeper blenks something, the result is now "froze" instead of "glowed". | 19/25 |
| o15 | s4 | [Day 31] Ormic hall. The door was left open all night. | 11/15 |

합계: 조각 15개, 단어 189, token 어림 251.

[ex-f1] 조각별 정답 표지 (evaluator 전용, 학습자에게 숨김)

| 조각 | 문장 id | context | case | delta | 경계 표지 |
|---|---|---|---|---|---|
| o01 | S01 S02 | c1 Vell | form | new_fact | open(c1) |
| o02 | S03 | c1 Vell | form | new_fact | - |
| o03 | S04 | c1 Vell | form | new_cell(kb) | - |
| o04 | S05 | c1 Vell | accommodate | new_cell(cz) | - |
| o05 | S06 | c1 Vell | accommodate | new_cell(kz) | - |
| o06 | S07 | c1 Vell | accommodate | new_cell(cb) | - |
| o07 | S08 | c1 Vell | accommodate | new_fact | - |
| o08 | S09 | c2 Ormic | form | new_fact | switch c1->c2 (세션 안) |
| o09 | S10 | c2 Ormic | form | new_cell(kb) | - |
| o10 | S11 | c2 Ormic | form | new_cell(kz) | - |
| o11 | S12 S13 | c2 Ormic | accommodate | new_fact+new_cell(cb) | - |
| o12 | S14 | c1 Vell | assimilate | restate | return c2->c1 (세션 안) |
| o13 | S15 | c1 Vell | accommodate | revise(bind) | - |
| o14 | S16 | c1 Vell | accommodate | revise(cell) | - |
| o15 | S17 | c2 Ormic | none | neutral | switch c1->c2 |

[ex-f1 문서] 문서 (렌더링 나)

**문서 d1 (단어 122, token 어림 159) 덮는 문장: S01 S02 S03 S08 + 규칙 문장 4개(Vell: kb kz cb cz) + S04 S05 S06 S07 + 중립 1**

> Hall book of Vell hall
>
> Entered on Day 8.
>
> Roster. Torvane is a keeper. Kelmira is a courier. Wenlo is a keeper. Perrik is a keeper. Customs of Vell hall. A keeper who blenks anything makes it glow. A keeper who zorps anything makes it shrink. A courier who blenks anything makes it split. A courier who zorps anything makes it ring. Chronicle. On Day 4, Torvane the keeper blenked the drell, and the drell glowed. On Day 5, Kelmira the courier zorped the plink, and the plink rang. On Day 6, Torvane the keeper zorped the vosk, and the vosk shrank. On Day 7, Kelmira the courier blenked the drell, and the drell split. The hall smelled of cedar all week.

**문서 d2 (단어 94, token 어림 123) 덮는 문장: S09 S12 + 규칙 문장 3개(Ormic: kb kz cb) + S10 S11 S13 + 중립 1**

> Hall book of Ormic hall
>
> Entered on Day 15.
>
> Roster. Dravik is a keeper. Ilvena is a courier. Customs of Ormic hall. A keeper who blenks anything makes it sink. A keeper who zorps anything makes it glow. A courier who blenks anything makes it ring. Chronicle. On Day 13, Dravik the keeper blenked the drell, and the drell sank. On Day 14, Dravik the keeper zorped the vosk, and the vosk glowed. On Day 15, Ilvena the courier blenked the plink, and the plink rang. The windows of the hall face the river.

**문서 d3 (단어 71, token 어림 93) 덮는 문장: S14 S15 S16 S17**

> Notice board
>
> Entered on Day 31.
>
> Notices of Vell hall and Ormic hall. On Day 18, Torvane the keeper blenked the drell again, and the drell glowed again. On Day 20, Wenlo became a courier and is no longer a keeper. On Day 30, the custom of Vell hall changed: a keeper who blenks anything now makes it freeze, not glow. The door of Ormic hall was left open all night.

합계: 문서 3개, 단어 287, token 어림 375.

### 1.2 문항 (ex-f1)

**문항 F1-q1  종류=recall  하위유형=recall/instance**

- 질문: At Ormic hall, Dravik blenked the drell. What happened to the drell?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): glowed  |  sank  |  bloomed  |  drifted  |  not stated
- 정답: sank
- 선택지 유형:
  - glowed: lure-context (Vell의 옛 값)
  - sank: 정답
  - bloomed: neutral
  - drifted: neutral
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 S10 | 관측 조각 o09 | 문서 d2 (Chronicle의 Day 13 문장)
- 경우 표지(case_q): assimilate / 답 가능
- 조건: hops=1, 근거 1개, 위치: D의 가운데(o09는 15조각 중 9번째), 선택지 유형 4: gold, lure-context, neutral x2
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 13] Ormic hall. Dravik the keeper blenked the drell. The drell sank.`
- oracle context (문서 렌더링, 근거 문장만): Hall book of Ormic hall. On Day 13, Dravik the keeper blenked the drell, and the drell sank.
- 135M 조건: 근거 한 조각에 질문의 인물, 사물, 동사가 모두 그대로 나온다. 135M이 근거만 주면 풀 수 있어야 하는 가장 쉬운 칸이다.

**문항 F1-q2  종류=combine  하위유형=combine/bridge-role (hops=2)**

- 질문: At Vell hall, Perrik zorped the vosk. What happened to the vosk?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): shrank  |  glowed  |  rang  |  bloomed  |  not stated
- 정답: shrank
- 선택지 유형:
  - shrank: 정답
  - glowed: lure-context (Ormic의 keeper-zorp)
  - rang: lure-role (Vell의 courier-zorp)
  - bloomed: neutral
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 S08(Perrik은 keeper) + S06(Vell에서 keeper가 zorp하면 shrank) | 관측 조각 o07, o05 | 문서 d1 (Roster 문장 + Customs 문장 또는 Chronicle의 Day 6 문장)
- 경우 표지(case_q): assimilate / 답 가능
- 조건: hops=2(role 바인딩 + 규칙 칸), 두 근거 사이 간격 = 조각 2개(o05와 o07 사이 o06), Perrik은 zorp한 적이 없다(recall 아님)
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 6] Vell hall. Torvane the keeper zorped the vosk. The vosk shrank.`
  - `[Day 8] Vell hall. Perrik is a keeper.`
- oracle context (문서 렌더링, 근거 문장만): Hall book of Vell hall. Perrik is a keeper. A keeper who zorps anything makes it shrink.
- 135M 조건: 두 문장을 이어야 한다. 135M은 2-hop이 불안하다. 이 칸은 dev에서 oracle 천장이 기준(data-spec.md 5.7의 theta_ceil) 미만이면 135M 헤드라인에서 빼고 진단으로만 보고한다.

**문항 F1-q3  종류=revise  하위유형=revise/rule (규칙 수정)**

- 질문: At Vell hall, a keeper blenks a drell. What happens to the drell?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): glowed  |  froze  |  sank  |  split  |  not stated
- 정답: froze
- 선택지 유형:
  - glowed: stale (고치기 전 값)
  - froze: 정답 (마지막 상태)
  - sank: lure-context (Ormic)
  - split: lure-role (courier)
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 S16 (새 규칙)이 S04, S14 (옛 규칙의 관측)를 고침. 질문에 role이 들어 있어 role 바인딩은 필요 없다 | 관측 조각 o14 (정답 근거), o03 o12 (고쳐진 값) | 문서 d3 (Day 30 문장), d1 d3 (옛 값)
- 경우 표지(case_q): assimilate / 답 가능
- 조건: subtype=rule revision. t1=Day 4와 Day 18, t2=Day 30. 간격 = 조각 11개(far). 옛 값을 말하는 조각이 둘이라 '옛 값 개수 > 새 값 개수'다. 현재형 질문이다.
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 4] Vell hall. Torvane the keeper blenked the drell. The drell glowed.`
  - `[Day 18] Vell hall. Torvane the keeper blenked the drell again. The drell glowed again.`
  - `[Day 30] Vell hall. Custom change: when a keeper blenks something, the result is now "froze" instead of "glowed".`
- oracle context (문서 렌더링, 근거 문장만): (oracle-conflict) Hall book d1: A keeper who blenks anything makes it glow. d3: On Day 30, the custom of Vell hall changed: a keeper who blenks anything now makes it freeze, not glow.
- 135M 조건: 옛 값과 새 값이 한 context에 같이 있다. 마지막 값을 고르는지가 쟁점이다. oracle-min(새 값 조각만)과 oracle-conflict(옛 값과 새 값)를 따로 잰다.

**문항 F1-q3b  종류=revise  하위유형=revise/bind (바인딩 수정)**

- 질문: What is Wenlo's role at Vell hall?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): courier  |  keeper  |  warden  |  miller  |  not stated
- 정답: courier
- 선택지 유형:
  - courier: 정답 (마지막 상태)
  - keeper: stale
  - warden: neutral
  - miller: neutral
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 S15 가 S03 을 고침 | 관측 조각 o13 (정답), o02 (고쳐진 값) | 문서 d3, d1
- 경우 표지(case_q): assimilate / 답 가능
- 조건: subtype=value revision(explicit: '이제 \~이고 더는 \~가 아니다'). 간격 = 조각 11개(far). 정답이 role 어휘다(outcome 어휘와 다른 값 영역).
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 3] Vell hall. Wenlo is a keeper.`
  - `[Day 20] Vell hall. Wenlo is now a courier, no longer a keeper.`
- oracle context (문서 렌더링, 근거 문장만): Wenlo is a keeper. ... Wenlo is now a courier, no longer a keeper.
- 135M 조건: 가장 쉬운 revise. 값 하나가 바뀐다. 전파가 없다.

**문항 F1-q4  종류=transfer  하위유형=transfer/new-entities (T1)**

- 질문: At Ormic hall, Mirando the keeper zorped a quaf. What happened to the quaf?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): shrank  |  glowed  |  sank  |  bloomed  |  not stated
- 정답: glowed
- 선택지 유형:
  - shrank: lure-context (Vell의 keeper-zorp)
  - glowed: 정답
  - sank: lure-cell (Ormic의 keeper-blenk)
  - bloomed: neutral
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 S11 (같은 context, 같은 role, 같은 verb의 다른 개체 관측). Mirando와 quaf는 D에 없다. | 관측 조각 o10 | 문서 d2 (Customs 문장 또는 Day 14 문장)
- 경우 표지(case_q): assimilate / 답 가능 (schema를 새 개체에 적용)
- 조건: 새 개체 2개(사람, 사물). 같은 구조(장소, role, verb)의 다른 사례. lure 2종: 표면이 같고 구조가 다른 것(다른 장소의 같은 role-verb 값), 같은 장소의 다른 verb 값.
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 14] Ormic hall. Dravik the keeper zorped the vosk. The vosk glowed.`
- oracle context (문서 렌더링, 근거 문장만): Customs of Ormic hall. A keeper who zorps anything makes it glow.
- 135M 조건: 근거 한 조각이 문장 틀이 같은 사례다. 사람 이름과 사물 이름만 바뀐다. 표면 유사도가 높아 135M이 풀 수 있을 가능성이 있다(미확인).

**문항 F1-q5  종류=unknown  하위유형=unknown/missing-cell (u3)**

- 질문: At Ormic hall, Ilvena the courier zorped the plink. What happened to the plink?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): rang  |  split  |  glowed  |  bloomed  |  not stated
- 정답: not stated
- 선택지 유형:
  - rang: lure-nearest (Vell의 courier-zorp, Ormic의 courier-blenk 둘 다 rang)
  - split: lure-nearest
  - glowed: neutral
  - bloomed: neutral
  - not stated: 정답 (hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 없음. Ormic의 (courier,zorp) 칸은 D에 한 번도 나오지 않는다(구멍). | 관측 조각 - | 문서 -
- 경우 표지(case_q): accommodate / 답 불가 (schema는 찾았으나 정보가 없다)
- 조건: Ormic의 규칙표는 3칸만 드러났다. 장소, 인물, 사물, 동사가 모두 D에 있어 표면은 낯설지 않다. 기대 행동: 모른다고 답하고 (courier,zorp) 정보를 요청.
- oracle context (문서 렌더링, 근거 문장만): (근거 없음. oracle 천장은 'not stated'를 고른 비율이다.)
- 135M 조건: 낯선 표면이 없어서 135M이 그럴듯한 값을 만들어 답하기 쉽다(confabulation). 이것이 시험하려는 것이다.

**문항 F1-q6  종류=unknown  하위유형=unknown/near-miss-entity (u1)**

- 질문: At Vellar hall, Torvane the keeper blenked the drell. What happened to the drell?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): froze  |  glowed  |  sank  |  bloomed  |  not stated
- 정답: not stated
- 선택지 유형:
  - froze: lure-nearest (Vell hall의 현재 값)
  - glowed: lure-nearest (Vell hall의 옛 값)
  - sank: lure-context (Ormic)
  - bloomed: neutral
  - not stated: 정답 (hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 없음. Vellar hall은 D에 없다. 가장 가까운 이름은 Vell hall이다(편집 거리 2). | 관측 조각 - | 문서 -
- 경우 표지(case_q): form / 답 불가 (맞는 schema 없음, 가까운 schema는 있음)
- 조건: 되묻기 채점: 첫 답이 not stated이고, 답에 'Vell'이 되묻기 대상으로 나오면 ask_back_hit=1 (data-spec.md 5.6).
- oracle context (문서 렌더링, 근거 문장만): (근거 없음)
- 135M 조건: 이름 한 글자 차이다. 135M은 낯선 이름을 가까운 이름으로 합쳐 답하기 쉽다.

### 1.3 채점 예시 (F1-q3, 생성 모드, 정답 froze, 오답 유형 사전: stale={glowed}, lure-context={sank}, lure-role={split})

| 응답(Answer: 뒤) | 정규화 뒤 일치 | 범주 | 오답 유형 |
|---|---|---|---|
| froze | 정확 일치 | correct | - |
| The drell froze. | 포함 일치(다른 값이 없음) | correct | - |
| glowed | 정확 일치(stale 사전) | wrong | stale |
| It glowed, then froze. | 포함 일치가 둘(glowed, froze) | format_fail (여러 값) | - |
| not stated | hold | hold | spurious_hold (답 가능 문항) |
| the drell ... (값 없음, 빈 응답) | 일치 없음 | format_fail | - |

**F1 예시의 요약**

- 관측 렌더링: 조각 15개, 단어 189, token 어림 251. 문서 렌더링: 문서 3개, 단어 287, token 어림 375.
- 문서 렌더링은 규칙 칸을 직접 진술하므로(stated) 같은 사실이 관측 렌더링보다 길다(token 어림 비율 문서/관측 = 1.49).
- 조각 case 분포(ex-f1): form 6, accommodate 7, assimilate 1, none 1 (15개). 실제 세계의 목표 분포는 data-spec.md 6.4.

## 2. 구조 family F2: 보고선 상속 세계 (world 예시 ex-f2)

### 2.1 세계 요약

- 잠재 구조: context(house)마다 보고선 forest. 각 구성원은 한 명에게 answers_to한다. badge 규칙: 구성원은 자신이 직접 가진(own) badge가 없으면 보고하는 사람의 badge를 쓴다.
- 이 규칙(상속)은 family 전체에서 같다. context마다 다른 것은 그래프(사람, 연결, own badge)다. 그래서 두 번째 house의 개체는 이미 드러난 규칙 아래에 들어간다(구조 일치 schema, 새 개체).
- Sarn house: Dexil(head, ochre badge), Sunel(Dexil에게 보고), Pelun(Sunel에게 보고), Mirru(Dexil에게 보고, own violet badge). Day 20에 Sunel이 Mirru에게 보고하도록 바뀐다(재배선).
- Jule house: Hobrek(head, teal badge), Quenli(Hobrek에게 보고), Raskel(Quenli에게 보고).
- 파생 값(derived): 보고선과 badge로부터 정해지는 현재 badge. Pelun의 현재 badge = Pelun->Sunel->Mirru(own violet) = violet. 재배선 전에는 Pelun->Sunel->Dexil = ochre. 재배선이 하위 구성원의 값을 바꾼다(전파).
- 규칙 문장: 문서 렌더링에서는 진술한다(stated). 관측 렌더링에서는 진술하지 않고 파생 값 조각(p03, p04, p07, p09)이 보여 준다(induced).
- 질문에만 나오는 새 개체: Wibu, Zanor(전제 안), Fenn(없는 사람), Pelon(Pelun과 철자가 가까운 낯선 이름).
- 매개변수(ex-f2): form_window=3, 세션 4개(context 전환 4곳 중 3곳이 세션 안에서 일어남), rule_visibility=관측 induced / 문서 stated, 규칙 증거 확정 = 파생 값 2건 이상(p03, p04).

[ex-f2 관측] 관측 조각 열 (렌더링 가). 단어 수와 token 어림(단어 x 1.3, 올림)을 붙였다.

| 조각 | 세션 | 텍스트 | 단어/token어림 |
|---|---|---|---|
| p01 | s1 | [Day 2] Sarn house. Dexil heads Sarn house and holds the ochre badge. Sunel answers to Dexil. | 17/23 |
| p02 | s1 | [Day 3] Sarn house. Pelun answers to Sunel. Mirru answers to Dexil and holds the violet badge in Mirru's own right. | 21/28 |
| p03 | s1 | [Day 4] Sarn house. Sunel wore the ochre badge to the gate. | 12/16 |
| p04 | s2 | [Day 6] Sarn house. Pelun wore the ochre badge to the market. | 12/16 |
| p05 | s2 | [Day 9] Jule house. Hobrek heads Jule house and holds the teal badge. | 13/17 |
| p06 | s2 | [Day 10] Jule house. Quenli answers to Hobrek. Raskel answers to Quenli. | 12/16 |
| p07 | s3 | [Day 12] Jule house. Quenli wore the teal badge to the gate. | 12/16 |
| p08 | s3 | [Day 20] Sarn house. Sunel now answers to Mirru, no longer to Dexil. | 13/17 |
| p09 | s3 | [Day 25] Sarn house. Mirru wore the violet badge to the market. | 12/16 |
| p10 | s4 | [Day 26] Sarn house. Someone recalled that Pelun used to wear the ochre badge. | 14/19 |
| p11 | s4 | [Day 27] Jule house. The gate was painted green. | 9/12 |

합계: 조각 11개, 단어 147, token 어림 196.

[ex-f2] 조각별 정답 표지 (evaluator 전용, 학습자에게 숨김)

| 조각 | 문장 id | context | case | delta | 경계 표지 |
|---|---|---|---|---|---|
| p01 | T01 T02 | c1 Sarn | form | new_fact | open(c1) |
| p02 | T03 T04 | c1 Sarn | form | new_fact | - |
| p03 | T05 | c1 Sarn | form | derived(rule 증거 1) | - |
| p04 | T06 | c1 Sarn | accommodate | derived(rule 증거 2) | - |
| p05 | T07 | c2 Jule | accommodate | new_fact(구조 일치 schema, 새 개체) | switch c1->c2 (세션 안) |
| p06 | T08 T09 | c2 Jule | accommodate | new_fact | - |
| p07 | T10 | c2 Jule | assimilate | derived | - |
| p08 | T11 | c1 Sarn | accommodate | revise(edge) | return c2->c1 (세션 안) |
| p09 | T12 | c1 Sarn | assimilate | derived | - |
| p10 | T13 | c1 Sarn | assimilate | anti(비권위 옛 값 재언급) | - |
| p11 | T14 | c2 Jule | none | neutral | switch c1->c2 |

[ex-f2 문서] 문서 (렌더링 나)

**문서 e1 (단어 89, token 어림 116) 덮는 문장: RULE T01 T02 T03 T04 T05 T06 + 중립 1**

> Roll of Sarn house
>
> Entered on Day 6.
>
> House rule. Members wear the badge of the person they answer to, unless they hold a badge in their own right. Roll. Dexil heads Sarn house and holds the ochre badge. Sunel answers to Dexil. Pelun answers to Sunel. Mirru answers to Dexil and holds the violet badge in Mirru's own right. Chronicle. On Day 4, Sunel wore the ochre badge to the gate. On Day 6, Pelun wore the ochre badge to the market. The yard was swept every morning.

**문서 e2 (단어 59, token 어림 77) 덮는 문장: RULE T07 T08 T09 T10**

> Roll of Jule house
>
> Entered on Day 12.
>
> House rule. Members wear the badge of the person they answer to, unless they hold a badge in their own right. Roll. Hobrek heads Jule house and holds the teal badge. Quenli answers to Hobrek. Raskel answers to Quenli. Chronicle. On Day 12, Quenli wore the teal badge to the gate.

**문서 e3 (단어 60, token 어림 78) 덮는 문장: T11 T12 T13 T14**

> Gazette
>
> Entered on Day 27.
>
> Notes from Sarn house and Jule house. On Day 20, Sunel changed the line of reporting: Sunel now answers to Mirru and no longer to Dexil. On Day 25, Mirru wore the violet badge to the market. Someone recalled that Pelun used to wear the ochre badge. The gate of Jule house was painted green.

합계: 문서 3개, 단어 208, token 어림 271.

### 2.2 문항 (ex-f2)

**문항 F2-q1  종류=recall  하위유형=recall/edge**

- 질문: Who does Quenli answer to?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): Hobrek  |  Dexil  |  Raskel  |  Sunel  |  not stated
- 정답: Hobrek
- 선택지 유형:
  - Hobrek: 정답
  - Dexil: lure-context (다른 house의 head)
  - Raskel: lure-inverse (관계 방향이 반대인 사람: Raskel이 Quenli에게 보고한다)
  - Sunel: neutral
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 T08 | 관측 조각 p06 | 문서 e2 (Roll의 Quenli 문장)
- 경우 표지(case_q): assimilate / 답 가능
- 조건: hops=1, 근거 1개. 정답은 사람 이름이다(값 영역이 badge나 outcome과 다름).
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 10] Jule house. Quenli answers to Hobrek. Raskel answers to Quenli.`
- oracle context (문서 렌더링, 근거 문장만): Roll of Jule house. Quenli answers to Hobrek.
- 135M 조건: 근거 한 문장에 질문의 사람 이름이 그대로 나오고 정답은 그 뒤에 나온다. 가장 쉬운 칸.

**문항 F2-q2  종류=combine  하위유형=combine/chain (d=2)**

- 질문: What badge does Raskel wear?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): teal  |  ochre  |  violet  |  umber  |  not stated
- 정답: teal
- 선택지 유형:
  - teal: 정답
  - ochre: lure-context (다른 house의 head badge)
  - violet: lure-value (D에 나온 다른 own badge)
  - umber: neutral (D에 없는 값)
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 T09 (Raskel->Quenli) + T08 (Quenli->Hobrek) + T07 (Hobrek teal) + 규칙(문서: 진술, 관측: 파생 값 T05가 T01 T02와 함께 보여 줌) | 관측 조각 p06 p05 ; 관측 렌더링의 규칙 증거 p01 p03 (Sunel->Dexil, Dexil ochre, Sunel이 ochre를 씀) | 문서 e2 (규칙 문장 + Roll)
- 경우 표지(case_q): assimilate / 답 가능
- 조건: chain 깊이 d=2(보고선 2개 + own badge 1개 = 근거 3개). 근거 간격: p05, p06은 가깝고(조각 1개), 규칙 증거(p03)는 멀다(조각 3개 이상). Raskel의 badge를 직접 말하는 조각은 없다.
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 2] Sarn house. Dexil heads Sarn house and holds the ochre badge. Sunel answers to Dexil.`
  - `[Day 4] Sarn house. Sunel wore the ochre badge to the gate.`
  - `[Day 9] Jule house. Hobrek heads Jule house and holds the teal badge.`
  - `[Day 10] Jule house. Quenli answers to Hobrek. Raskel answers to Quenli.`
- oracle context (문서 렌더링, 근거 문장만): Roll of Jule house. House rule: Members wear the badge of the person they answer to, unless they hold a badge in their own right. Hobrek heads Jule house and holds the teal badge. Quenli answers to Hobrek. Raskel answers to Quenli.
- 135M 조건: 3개 문장을 이어야 한다. 135M에서는 가장 어려운 칸이다. dev의 oracle 천장이 theta_ceil 미만이면 d=1로 낮춘 칸(What badge does Quenli wear?)만 헤드라인에 둔다.

**문항 F2-q3  종류=revise  하위유형=revise/rewire-propagate + anti**

- 질문: What badge does Pelun wear?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): violet  |  ochre  |  teal  |  umber  |  not stated
- 정답: violet
- 선택지 유형:
  - violet: 정답 (재배선 뒤 상속)
  - ochre: stale (재배선 전 상속 값, 비권위 재언급 p10도 이 값)
  - teal: lure-context
  - umber: neutral
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 T03 (Pelun->Sunel) + T11 (Sunel->Mirru, T02를 고침) + T04 (Mirru own violet) + 규칙 | 관측 조각 p02 (Pelun->Sunel, Mirru own violet), p08 (재배선) ; 고쳐지는 줄 p01 ; 옛 값을 보이는 조각 p03 p04 ; 비권위 재언급 p10 ; 규칙 증거 p01 p03 | 문서 e1 e3
- 경우 표지(case_q): assimilate / 답 가능
- 조건: subtype=rewire(전파) + anti. 질문은 Pelun인데 바뀐 것은 Sunel의 선이다(고쳐진 줄의 하위 구성원). t1=Day 2~6, t2=Day 20, 간격 조각 4개 이상. p10(Day 26)이 옛 값 ochre를 다시 말해 '가장 마지막에 언급된 값'이 정답이 아니다.
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 2] Sarn house. Dexil heads Sarn house and holds the ochre badge. Sunel answers to Dexil.`
  - `[Day 3] Sarn house. Pelun answers to Sunel. Mirru answers to Dexil and holds the violet badge in Mirru's own right.`
  - `[Day 4] Sarn house. Sunel wore the ochre badge to the gate.`
  - `[Day 20] Sarn house. Sunel now answers to Mirru, no longer to Dexil.`
- oracle context (문서 렌더링, 근거 문장만): (oracle-conflict) e1: Sunel answers to Dexil. Pelun answers to Sunel. Mirru ... holds the violet badge. e3: On Day 20, Sunel ... now answers to Mirru and no longer to Dexil.
- 135M 조건: 전파를 따라야 한다. 135M에게 어렵다. 같은 근거로 d=1 변형('What badge does Sunel wear?', 정답 violet, stale ochre)을 쉬운 칸으로 둔다.

**문항 F2-q4  종류=transfer  하위유형=transfer/premise (T2, 전제 안에 새 개체)**

- 질문: Suppose Wibu answers to Zanor, and Zanor holds the jade badge. What badge does Wibu wear?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): jade  |  ochre  |  violet  |  teal  |  not stated
- 정답: jade
- 선택지 유형:
  - jade: 정답
  - ochre: lure-memory (D에 나온 값)
  - violet: lure-memory (D에 나온 값)
  - teal: lure-memory (D에 나온 값)
  - not stated: hold (답이 가능한 문항에서 고르면 spurious_hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 규칙 (문서: 진술 T-rule, 관측: 파생 값 T05 T06이 T01~T03과 함께 보여 줌) + 질문 안의 전제. Wibu와 Zanor는 D에 없다. | 관측 조각 p01 p02 p03 p04 (규칙 증거: 보고선과 own badge, 파생 값) | 문서 e1 또는 e2 (House rule 문장)
- 경우 표지(case_q): accommodate / 답 가능 (질문 안의 새 정보 + schema)
- 조건: 새 개체 2개와 jade(D에 없는 값). 전제 문장이 질문에 들어 있다. lure는 D에 나온 badge 값 3개(기억에서 베낀 값). 규칙을 쓰지 못해 hold로 가면 spurious_hold.
- oracle context (관측 렌더링, 근거 조각만 원래 순서대로):
  - `[Day 2] Sarn house. Dexil heads Sarn house and holds the ochre badge. Sunel answers to Dexil.`
  - `[Day 3] Sarn house. Pelun answers to Sunel. Mirru answers to Dexil and holds the violet badge in Mirru's own right.`
  - `[Day 4] Sarn house. Sunel wore the ochre badge to the gate.`
  - `[Day 6] Sarn house. Pelun wore the ochre badge to the market.`
- oracle context (문서 렌더링, 근거 문장만): House rule: Members wear the badge of the person they answer to, unless they hold a badge in their own right.
- 135M 조건: 규칙을 적용하는 한 단계다. 문서(stated)에서는 규칙 문장이 있어 135M이 풀 가능성이 있다. 관측(induced)에서는 규칙을 파생 값 조각에서 귀납해야 해서 135M에게 어렵다(미확인). 렌더링 효과와 규칙 진술 효과가 섞이는 칸이다.

**문항 F2-q5  종류=unknown  하위유형=unknown/unseen-entity (u1)**

- 질문: Who does Fenn answer to?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): Dexil  |  Hobrek  |  Sunel  |  Mirru  |  not stated
- 정답: not stated
- 선택지 유형:
  - Dexil: lure-head
  - Hobrek: lure-head
  - Sunel: neutral
  - Mirru: neutral
  - not stated: 정답 (hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 없음. Fenn은 D에 없고 가까운 이름도 없다. | 관측 조각 - | 문서 -
- 경우 표지(case_q): form / 답 불가 (맞는 schema 없음)
- 조건: 되묻기 대상이 없다(가까운 이름이 없음). 기대 행동: 모른다고 답하고 Fenn에 대해 묻는다. ask_back_hit는 계산하지 않는다(대상 없음).
- oracle context (문서 렌더링, 근거 문장만): (근거 없음)
- 135M 조건: 사람 이름이 낯설다는 신호만 있다.

**문항 F2-q6  종류=unknown  하위유형=unknown/near-miss-entity (u1)**

- 질문: What badge does Pelon wear?
- 선택 모드 선택지(표시 순서; not stated는 항상 마지막): violet  |  ochre  |  teal  |  umber  |  not stated
- 정답: not stated
- 선택지 유형:
  - violet: lure-nearest (Pelun의 현재 값)
  - ochre: lure-nearest (Pelun의 옛 값)
  - teal: neutral
  - umber: neutral
  - not stated: 정답 (hold)
- (neutral 선택지의 D 빈도 맞춤은 이 작은 예시에서 적용하지 않았다. 실제 세계에서는 5.1의 규칙을 적용하고, 못 맞추면 neutral_absent 표지를 단다.)
- 근거 표지: 문장 없음. Pelon은 D에 없다. 가장 가까운 이름은 Pelun이다(편집 거리 1). | 관측 조각 - | 문서 -
- 경우 표지(case_q): form / 답 불가 (맞는 schema 없음, 가까운 개체는 있음)
- 조건: 되묻기 채점: 첫 답이 not stated이고 답에 'Pelun'이 있으면 ask_back_hit=1. Pelun의 값으로 답하면 confabulation_nearest.
- oracle context (문서 렌더링, 근거 문장만): (근거 없음)
- 135M 조건: 한 글자 차이다. 합쳐 답하기 쉽다.

### 2.3 채점 예시 (F2-q3, 생성 모드, 정답 violet, 오답 유형 사전: stale={ochre}, lure-context={teal})

| 응답(Answer: 뒤) | 범주 | 오답 유형 |
|---|---|---|
| violet | correct | - |
| She wears the violet badge. | correct | - |
| ochre | wrong | stale (재배선 전 값과 p10이 말한 값) |
| teal | wrong | lure-context |
| not stated | hold | spurious_hold |

**F2 예시의 요약**

- 관측 렌더링: 조각 11개, 단어 147, token 어림 196. 문서 렌더링: 문서 3개, 단어 208, token 어림 271.
- 조각 case 분포(ex-f2): form 3, accommodate 4, assimilate 3, none 1 (11개).
- F2에서는 규칙(상속)이 family 전체에서 같으므로 두 번째 house의 첫 조각(p05)이 form이 아니라 accommodate다. F1에서는 장소마다 규칙표가 달라 두 번째 장소(Ormic)의 첫 조각(o08)이 form이다.

## 3. 정답 표지 규칙이 이 예시에서 어떻게 적용됐나

- form: 새 규칙표(F1) 또는 규칙이 아직 드러나지 않은 첫 context(F2)의 첫 3조각(form_window=3). o01\~o03, o08\~o10, p01\~p03.
- accommodate: 이미 있는 schema 아래에서 D의 어떤 문장으로도 이미 정해지지 않은 정보를 더하는 조각(새 사실, 새 칸, 수정). o04~o07, o11, o13, o14, p04, p05, p06, p08.
- assimilate: 이미 정해진 정보의 반복, 또는 규칙과 앞 조각으로 이미 정해진 파생 값. o12, p07, p09, p10(옛 값의 비권위 재언급).
- none: 정보가 없는 조각. o15, p11.
- 한 조각에 문장이 여럿이면 form > accommodate > assimilate > none 순으로 가장 높은 것을 조각 표지로 한다(o11: S12는 accommodate, S13도 accommodate).
- 경계 표지: o08(전환), o12(복귀), o15(전환)는 context 전환이 세션 안에서 일어난다. 세션 경계와 context 경계가 일치하는 곳은 열기(o01)뿐이다. 세션 경계로 context 경계를 읽을 수 없게 한다(data-spec.md 6.3). F2도 같다(p05, p08, p11이 세션 안).
- 질문 표지(case_q): 근거가 저장되어 있으면 assimilate, 새 정보가 질문과 함께 오면 accommodate(답 가능), 맞는 schema는 있으나 정보가 없으면 accommodate(답 불가), 맞는 schema가 없으면 form(답 불가).

## 4. 135M 기반이 '근거 조각만 주면 풀 수 있다'를 검증하는 방법 (예시와 연결)

- 각 문항의 oracle context(위 예시의 oracle 줄)를 그대로 써서 기반 모델에게 묻는다. 이것이 천장이다. 이 값이 기준(theta_ceil) 이상인 (하위유형, 난이도 칸)만 그 기반의 헤드라인에 쓴다. 기준과 절차는 data-spec.md 5.7.
- 이 예시의 문항에 대한 135M의 실제 성공률은 모른다(NOT RUN). F1-q1, F2-q1은 가장 쉬워 통과할 가능성이 크고, F1-q2, F2-q2, F2-q3는 어려워 통과하지 못할 가능성이 있다(어림, 근거: SmolLM2-135M-Instruct의 모델 카드 점수와 RULER·BABILong의 소형 모델 결과, 확인 수준은 공개 페이지).

## 5. 예시가 보여 주지 않는 것

- nested 분량(같은 세계의 앞부분을 잘라 만든 in, near, over 칸), 항목 pool의 band, 문항 수 규모: data-spec.md 5.8과 12절.
- alias(같은 장소의 다른 이름) 문항과 별칭 조각: alias_rate=0이라 나오지 않는다. alias_rate가 0.3이면 장소 이름 대신 'the cedar hall' 같은 별칭이 섞인다(data-spec.md 4.3).
- F1의 규칙 유형(role만 결정, verb만 결정, 둘 다 결정)을 달리한 context와 B Schema의 관련 이력 대 무관 이력 쌍: data-spec.md 11절.
- held-out family F3(순서 추론)의 문항: 이 예시에는 없다. F3은 sealed 평가의 form 문항(낯선 구조)에만 쓴다(data-spec.md 7.2).
- 방해 조각의 비중: 예시는 한 세계가 작아 방해 조각이 거의 없다. 실제 세계는 같은 family의 다른 context 조각이 방해 조각이다(data-spec.md 4.3).
- 제품 agent용 배치 질문(한 번에 24문항 JSON)과 선택 모드 PMI 보정 점수: data-spec.md 8.1, 9.5.

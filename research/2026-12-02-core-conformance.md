# Melete 핵심 재진술과 설계 문서의 정합 대조: 기록 (2026-12-02)

**상태 라벨:** 이 기록은 2026-12-02 사용자 진술(**USER**, 원문 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md))을 기준으로 설계 문서를 대조하고 고친 내역이다. 판정과 조치는 **PROPOSAL**이다. 구현, 학습, 실험, 비용 지출은 없다(**NOT RUN**). 작성: 2026-12-02.

## 1. 한 일

사용자가 Melete의 핵심(학습 방식, 목표, 시험 2 track, 세 기제)을 다시 밝히고 「변할 수 없는 핵심」이라고 했다. 지금까지의 설계 문서가 그 핵심과 일치하는지, 포괄하는지를 항목별로 대조하고 어긋난 곳을 고쳤다. 항목별 정리와 대조표는 [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md)에 있다. 이 기록은 방법, 본 범위, 고친 곳, 검증을 남긴다.

## 2. 방법과 본 범위

| 단계 | 내용 |
|---|---|
| 원문 고정 | 사용자 메시지를 세션 기록에서 그대로 떠서 출처 기록의 블록에 넣고 글자 단위로 대조했다 |
| 저장소 갱신 | 작업 전에 원격을 받아 왔다. 2026-11-18 이후 동기화 커밋 7개가 있었다(링크 일괄 변환 2개, 2026-11-22 Ali 지적과 A/B/C 실험, 2026-11-23·24 보충) |
| 대조 | 핵심 항목마다 해당하는 문서와 절을 찾아 일치, 부분, 용어 충돌, 순서 차이로 판정했다. 찾는 데는 낱말 검색과 해당 절의 직접 열람을 썼다 |
| 직접 읽은 곳 | 헌장 §1–§4, 아키텍처 §1–§4, 평가 §4, 로드맵의 머리 상자·phase 표·결정 표, 청사진 §2–§4·§6의 해당 행, 아인슈타인 테스트의 한눈에 보기·§2–§5·§10, POC 문서의 한눈에 보기·§12, 논문 계획의 한눈에 보기·§2–§3, 2026-11-22 논의 원문과 A/B/C 설계 전체, 2026-11-23·24 보충 일부 |
| 읽지 않은 곳 | 위 문서들의 나머지 절 전부, docs/02–04, docs/06–07, docs/10–14의 본문. 낱말 검색으로 걸린 줄만 보았다 |
| 문헌 조회 | HOPE와 Sleep의 공개 구현을 웹 검색으로 조회했다. 검색 요약 수준이며 논문과 저장소를 직접 열어 확인하지 않았다 |

## 3. 판정 요약

| 핵심 | 판정 | 한 줄 |
|---|---|---|
| CORE-1 동화·조절 | 용어 충돌 | 문서들이 accommodation을 「분기·create」에 붙였다. 사용자 정의는 찾은 schema의 online update다 |
| CORE-2 목표(inductive bias) | 부분 | 헌장 4층과 아인슈타인 테스트 설계는 있었고 목표 문장은 없었다 |
| CORE-3 시험 2 track | 순서 차이 | 쉬운 시험이 먼저라는 순서와 이름이 없었다 |
| CORE-3b 배포 전 비교 | 부분 | 명시된 시험이 없었다 |
| CORE-3c 추론 시점 비교 | 부분 | agent 방식 대조군, 호출마다의 context 길이, e2e 시간, 「마지막에 과제」 형식이 없었다 |
| CORE-4 schema store | 부분, 순서 차이 | weight로 정의한다는 점과 DRAM 계층이 없었다. 로드맵은 외부화를 P4에 둔다 |
| CORE-5 context switch | 부분 | 찾지 못했을 때 되묻는 행동이 흩어져 있었다 |
| CORE-6 system 1/2 통합 추론 | 부분 | 빠르기의 순서는 맞는다. 동화에서 loop와 depth를 함께 줄이는 장치는 첫 학습 단계의 설계에 없다 |
| 출발점 HOPE(Sleep) | 순서 차이 | 재료는 같고 Sleep이 P4에 있다 |

## 4. 고친 곳

| 파일 | 고친 내용 | 방식 |
|---|---|---|
| [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) | 신설. 핵심 항목, 용어 정렬, 정합 대조표, 두 track의 시험 초안, HOPE 위의 구현 대응, 로드맵 재편안, 결정 D-48~D-54 | 새 문서 |
| [01-intent-and-charter.md](/home/jimmy/repos/full-continual-learning/docs/01-intent-and-charter.md) | §2-1 「변할 수 없는 핵심」 추가 | 삽입 |
| [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) | 머리에 보충: 문맥 head와 context switch의 세 경우, schema를 담는 weight의 정의 | 삽입 |
| [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) | §11 시험의 두 track 추가 | 삽입 |
| [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) | 머리 상자 보충(용어, 시험의 순서, 출발점), 결정 D-48~D-54, 변경 기록 행. phase 표와 종료 gate는 그대로 | 삽입 |
| [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) | OPEN-25: 이번 진술에 따른 계산은 추정하지 않았다는 표시 | 삽입 |
| [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md) | BF-E1을 조절(accommodation), BF-E2를 schema formation으로 바꾸고 관련 문구를 고쳤다(8곳. 그 가운데 accommodation을 schema formation으로 바꾼 것은 6곳). flow FL-2의 이름을 「불일치와 조절·형성」으로. §2.6 세 기제 묶음과 세 경우 추가. 머리 주석 | 이름 변경과 삽입 |
| [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) | 한눈에 보기에 보충: 이 시험은 둘째 track이고 재려는 것은 inductive bias | 삽입 |
| [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) | 한눈에 보기에 보충: 대조군과 추론 시점 비교의 대응, 빠진 것 셋. feature 대응표의 BF-E1·BF-E2 이름과 FL-2 이름을 docs/16에 맞춤 | 삽입과 이름 변경 |
| [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md) | 「accommodation」(분기·create의 뜻) 21곳을 「schema formation」으로. PAPER-3 제목 포함. 머리 주석 | 이름 변경과 삽입 |
| [README.md](/home/jimmy/repos/full-continual-learning/README.md) | 읽는 순서 표에 docs/20 행, 2026-12-02 절 | 삽입 |
| [doc16-appendices.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/doc16-appendices.md) | 색인의 FL-2 이름을 docs/16에 맞춤 | 이름 변경 |
| 출처 | [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md) 신설, manifest 항목 1개, 사용자 진술 목록에 U-T16(2026-11-22 위치)과 U-T17(2026-12-02 위치) | 새 파일과 추가 |

고치지 않은 것은 다음과 같다.

- 로드맵의 phase 표, 종료 gate, 작업 단위, 비용 수치. 재편은 사용자 결정(D-54) 뒤의 작업이다.
- docs/09 본문과 docs/03·05·06·11의 「accommodation」. docs/09 본문은 그대로 두고 머리 주석으로 읽는 법을 적었다. docs/03·05·06·11의 것은 문헌의 용어를 옮긴 서술이라 그대로 두었다(docs/11의 열린 질문 한 곳은 옛 뜻의 accommodation이다). 2026-11-18 조사 기록([2026-11-18-blueprint-et-design.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design.md)의 한 곳과 부록 [related-work.md](/home/jimmy/repos/full-continual-learning/research/2026-11-18-blueprint-et-design/related-work.md)의 세 곳)의 accommodation도 옛 뜻(분기·create)이다. 그날의 기록이라 고치지 않았다.
- 2026-11-22의 A/B/C 설계 문서. 다른 작성자의 기록이고 이번 진술과 충돌하지 않는다. docs/20 §5.1에서 대응만 적었다.
- 평가 family의 번호와 정의, 아인슈타인 테스트의 정의와 사다리.

## 5. 사용자 결정 대기

새 결정은 D-48~D-54다(로드맵 §10, docs/20 §8). 이번 진술과 이어지는 기존 결정(N-1, D-21, D-24, D-01, D-15, D-20, D-30, N-4)은 docs/20 §8의 둘째 표에 있다. 사용자가 번호를 들어 확정한 것은 없다.

## 6. 링크 표기에 관한 기록

2026-11-18에 동기화 작업이 저장소의 로컬 절대 경로 링크 1,004개를 저장소 상대 경로로 바꿨다(커밋 두 개). 대조 작업 때 이 문제를 사용자에게 물었고, 사용자가 2026-12-02에 「절대경로 유지」라고 답했다. 그에 따라 한 일은 셋이다.

| 한 일 | 내용 |
|---|---|
| 링크 되돌리기 | Markdown 77개 파일의 상대 경로 로컬 링크 1,186개를 `/home/jimmy/repos/full-continual-learning/<경로>` 꼴로 바꿨다. 코드 블록 안은 건드리지 않았고 링크 글자와 본문은 그대로다 |
| 규칙 명시 | [SYNC_POLICY.md](/home/jimmy/repos/full-continual-learning/SYNC_POLICY.md)에 「로컬 링크 표기」 절을, [AGENTS.md](/home/jimmy/repos/full-continual-learning/AGENTS.md)에 한 문단을 더했다. 다른 작성자가 다시 상대 경로로 바꾸지 않게 하려는 것이다 |
| 검사 도구 | `tools/validate_docs.py`가 위 접두를 저장소 루트로 바꿔 해석하게 했다(다른 위치의 clone에서도 통과). 상대 경로 로컬 링크는 오류로 보고한다. 2026-11-17 검토의 N-10 가운데 이 부분이 이것으로 정해졌다 |

이 표기의 링크는 GitHub 웹 화면에서는 눌리지 않는다.

## 7. 검증

| 검사 | 결과 |
|---|---|
| 사용자 원문 대조 | 출처 기록의 블록이 세션 기록에서 뜬 원문과 글자 단위로 같다 |
| 문서 검사(`tools/validate_docs.py`) | errors 0 (커밋 직전 실행. 수치는 커밋 메시지에 적는다) |
| 공개 안전성 | 추가된 줄에 비공개 경로, 이메일, IP, 키, 금액 기호가 없다(추가 줄 전체를 정규식으로 검사) |
| 독립 검토 | 앞 대화를 모르는 검토자가 사용자 원문과 수정본을 대조했다. 고쳐야 함 5건, 권고 8건, 사소함 6건이 나왔고 모두 반영했다 |

독립 검토가 잡은 것 가운데 원문에 대한 충실성과 관련된 것은 다음과 같다.

| 지적 | 조치 |
|---|---|
| 「주관은 schema다」로 바꿔 쓰고 사용자의 말로 인용했다. 원문은 「해당 주관이 … schema를 요구하는」이다 | 원문 구절을 그대로 싣고 두 가지 읽기를 OPEN으로 적었다(docs/20 CORE-2, docs/01, docs/17, 출처 기록) |
| D-48의 추천 이유를 「원문의 순서」라고만 썼는데 추천안에는 원문에 없는 조건(통과 뒤, 각 단계의 주 판정)이 있다 | 조건은 작성자의 해석이라고 밝혔다 |
| 되묻기 뒤에 create로 잇는 순서를 사용자 진술처럼 썼다 | 사용자가 말한 범위와 제안을 나눠 적었다(docs/20 §3·§6.4·§8, docs/16 §2.6) |
| docs/20 §2를 USER라 하고 출처 기록은 항목 나누기를 PROPOSAL이라 해서 어긋났다 | 내용은 USER, 번호와 묶음은 작성자의 정리라고 양쪽에 같게 적었다 |
| CORE-6을 일치로 판정했다 | 부분으로 낮췄다. 순서는 맞고 loop·depth를 함께 줄이는 장치가 첫 학습 단계에 없다 |
| N-1을 풀렸다고 단정했다 | 「그렇게 읽는다, 확인 필요」로 낮췄다 |

## 8. 이 작업으로 성립하지 않는 것 (NOT RUN)

어떤 기제도 구현하지 않았고 어떤 시험도 돌리지 않았다. HOPE와 Sleep의 구현을 내려받거나 실행하지 않았다. 두 track의 시험 초안, schema를 weight로 정의하는 후보, 로드맵 재편안은 제안이며 사용자가 승인한 것이 아니다. 비용은 계산하지 않았다.

## 9. 2026-12-02 결정의 반영

사용자가 대조 보고의 다섯 질문에 답했다(원문 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 「사용자 원문: 결정」 블록). D-54(로드맵 재편), D-49(무학습 단계의 역할), D-50(HOPE 출발의 뜻)은 추천안대로 정해졌고, CORE-2의 읽기는 「그 주관이 인과를 가지고 형성된 schema를 시험이 요구한다」로, 로컬 링크는 절대 경로로 정해졌다. 이 기록의 커밋에서는 결정의 기록, CORE-2 문장의 수정(docs/20·01·17), 링크 되돌리기까지 했다. 로드맵, 계산 계획, 논문 계획, POC 문서를 다시 쓰는 일은 다음 작업이다.

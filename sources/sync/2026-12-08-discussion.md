# 2026-12-08 논의: 역할 분배, 장비, 작업 방식

이 문서는 2026-12-08에 사용자가 입력한 진술의 원문과 그 범위를 보존하는 기록이다. 형식은 [2026-12-03-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-03-discussion.md)와 [SYNC_POLICY.md](/home/jimmy/repos/full-continual-learning/SYNC_POLICY.md)를 따른다. 아래 블록은 문구를 그대로 옮겼다(오타도 그대로다). 다른 세션의 메시지나 전체 대화 export가 아니다. 이 기록은 2026-12-23에 감독 세션이 자기 대화 기록에서 옮겨 적었다. 생략한 곳은 생략했다고 적었다.

## 사용자 원문

사용자는 이 저장소의 P0·P1 작업을 여러 agent 세션으로 나눠 진행하게 했고, 그 가운데 한 세션을 감독·감사 역할로 정했다. 그 감독 세션이 2026-12-08에 받은 진술은 다음 둘이다.

**(1) 두 물음에 대한 답.** 감독 세션이 현재 상태를 보고하면서 두 가지를 물었다. 첫째는 「제 권한: 두 세션에 직접 지시를 보낼지, 읽고 보고만 할지입니다」였고, 둘째는 「두 세션의 경계: 추천은 벤치마크 세션이 P0(시험대, data, 채점, 대조 방식)를 맡고 melete session이 P1(모델)을 맡는 것입니다」였다(두 물음 모두 뒤 문장을 생략했다). 사용자의 답은 아래와 같다. 같은 메시지의 앞 문장은 작업을 돌리는 도구(이 저장소 밖)에 관한 지시라 옮기지 않았다.

```text
(앞 문장 생략) 그리고 정해줄것 1. 지시해, 2. 동의함
```

**(2) 역할, 장비, 작업 방식.** 같은 날 뒤에 보낸 메시지의 전문이다.

```text
1. 역활 분배
melete audit : supervisor/audit/skill orchestrator update
melete benchmark : benchmark set 구성 및 update, test
melete : melete main 개발

2. infra
runcrate, oci, blaze를 적극 활용. 노트북 사용 금지

3. 작업방식
master plan을 반드시 마련하고 phase별 세부 plan 존재함.
작업이 완료시 master plan, phase 세부 plan 기준 보고를 해야함
```

| 원문의 부분 | 읽기 | 반영 |
|---|---|---|
| 「1. 지시해」 | 감독 세션이 두 역할에 직접 지시한다 | 작업의 운영(이 저장소 밖) |
| 「2. 동의함」 | 시험대 쪽이 P0(시험대, data, 채점, 대조 방식)를 맡고 모델 쪽이 P1(모델)을 맡는다 | [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md)와 [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md)의 담당. 두 쪽의 접점은 [22-p0-p1-contract.md](/home/jimmy/repos/full-continual-learning/docs/22-p0-p1-contract.md)다 |
| 「melete audit : supervisor/audit/skill orchestrator update」, 「melete benchmark : benchmark set 구성 및 update, test」, 「melete : melete main 개발」 | 세 역할이다: 감독과 감사, benchmark set의 구성·갱신·시험, Melete 본 개발 | 위와 같다 |
| 「runcrate, oci, blaze를 적극 활용. 노트북 사용 금지」 | 계산은 빌린 GPU 인스턴스(runcrate)와 클라우드의 CPU 서버(OCI)에서 하고 노트북은 쓰지 않는다 | docs/21의 머리 「장비에 관한 주」와 §1.1, [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10-1의 2026-12-23 주석, 결정 D-04·D-82의 노트북 부분 |
| 「master plan을 반드시 마련하고 phase별 세부 plan 존재함. 작업이 완료시 master plan, phase 세부 plan 기준 보고를 해야함」 | 전체 계획과 phase별 세부 계획을 두고, 작업이 끝나면 두 계획을 기준으로 보고한다 | 작업의 운영. 이 저장소에서는 docs/09가 전체 로드맵이고 docs/18과 docs/21이 phase의 상세 계획이다 |

사용자 진술 목록의 번호는 U-T20이다.

## 해석과 한계

- 사용자가 정한 것은 원문의 문장이다. 아래는 감독 세션의 읽기이고 사용자가 정한 문장이 아니다.
  - 「test」는 판정용 실행(종료 gate, 봉인한 판독)을 시험대 역할이 돌린다는 뜻으로 읽었다. 모델 역할이 만든 군의 판정 실행도 여기 든다.
  - 「적극 활용」은 쓰라는 방향이고 금액의 승인은 아니라고 읽었다. 금액의 상한은 2026-12-23에 승인됐다([2026-12-23-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-23-discussion.md)).
  - 실행기(CLI와 runtime)는 시험의 도구이므로 시험대 역할에 두었다.
- **「blaze」가 무엇을 가리키는지 확인하지 못했다.** 감독 세션은 객체 저장소 서비스로 읽었고 사용자에게 확인을 청했다. 2026-12-23까지 쓰지 않았다.
- 이 진술은 감독 세션이 같은 날 올린 승인 요청(P0와 P1의 첫 구간의 착수, 코드의 위치, host의 준비 등)에 대한 항목별 답이 아니다. 그 항목은 2026-12-23의 「승인」 전까지 답이 없는 것으로 두었다.
- 세 역할의 이름은 원문 그대로다. 2026-12-23부터는 두 역할을 세션이 아니라 역할별 소유 경로와 작업 branch로 유지한다(2026-12-23 기록의 「해석과 한계」).
- 이 날 구현·학습·실험·비용 지출은 없었다.

## 대응 문서

| 문서 | 반영 |
|---|---|
| [21-p1-melete-mvp.md](/home/jimmy/repos/full-continual-learning/docs/21-p1-melete-mvp.md) | 머리의 「장비에 관한 주」, §1.1의 USER 2026-12-08, 노트북에 기대던 서술과 시간 어림에 「2026-12-03 어림(노트북 기준)」 표시(2026-12-23 병합) |
| [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) | §1.1의 U-T20 행, §10-1 자원 표와 D-04·D-59·D-82 행의 2026-12-23 주석. 본문의 노트북 서술은 지우지 않았다 |
| [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) | **아직 반영하지 않았다.** 장비 서술이 2026-12-03판(노트북 기준) 그대로다. 시험대 역할의 문서 작업에서 고친다 |
| [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) | 머리에 2026-12-23 주석(노트북을 쓰지 않는다는 것과 승인된 상한). 추정 본문은 다시 계산하지 않았다 |

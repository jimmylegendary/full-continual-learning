# 로드맵 재편 기록: 세 군의 사다리, 무학습 시험대, 시험의 두 track (2026-12-02)

**상태 라벨:** 이 기록은 2026-12-02 사용자 결정(**USER**, 원문 [2026-12-02-discussion.md](/home/jimmy/repos/full-continual-learning/sources/sync/2026-12-02-discussion.md)의 「사용자 원문: 결정」 블록)에 따라 설계 문서를 다시 쓴 작업의 기록이다. 다시 쓴 내용은 **PROPOSAL**이고 규모와 비용은 **ESTIMATE**다. 구현, 학습, 실험, 비용 지출은 없다(**NOT RUN**). 작성: 2026-12-02.

## 1. 한 일

사용자가 2026-12-02에 Melete의 변할 수 없는 핵심을 밝히고([20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md)), 같은 날 로드맵을 핵심에 맞춰 다시 쓰기로 정했다(D-54). 그에 따라 문서 여덟 개를 다시 쓰거나 고쳤다.

| 문서 | 한 일 |
|---|---|
| [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) | 하나의 본문으로 다시 썼다. 세 군(Transformer, HOPE(Sleep), Melete)의 사다리, P0(시험대)~P6(ET)의 새 정의, 시험의 배정, P1의 작업 T01~T26과 arm, 결정 표 D-01~D-77 |
| [18-poc-nonparametric.md](/home/jimmy/repos/full-continual-learning/docs/18-poc-nonparametric.md) | P0(시험대)로 다시 썼다. 추론 시점 시험(TR-1B)의 시험대, Transformer 방식 대조군 여섯, 재는 값과 장부, 검증 V0-18~30, 작업 P0-T22~T39, 실행 행렬 |
| [19-paper-plan.md](/home/jimmy/repos/full-continual-learning/docs/19-paper-plan.md) | 새 phase에 맞춰 논문 여덟 편의 제목, 주장, 초록, 실험 설계를 다시 썼다 |
| [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md) | 새 phase 정의로 계산과 비용을 다시 추정했다. 금액 표기를 USD로 바꿨다 |
| [16-ideal-blueprint.md](/home/jimmy/repos/full-continual-learning/docs/16-ideal-blueprint.md) | feature × phase 해상도 표를 새 phase로 다시 썼다. 비모수 기억을 제품의 대역이 아니라 대조군으로 고쳤다 |
| [17-einstein-test.md](/home/jimmy/repos/full-continual-learning/docs/17-einstein-test.md) | 사다리의 단과 phase의 대응을 고쳤다. 정의, 누수 통제, 판정 형식은 그대로다 |
| [08-evaluation.md](/home/jimmy/repos/full-continual-learning/docs/08-evaluation.md) | 시험의 두 track과 평가 family의 대응 표를 썼다 |
| [05-integrated-architecture.md](/home/jimmy/repos/full-continual-learning/docs/05-integrated-architecture.md) | 세 군의 구성 표를 더했다 |

이전 판은 커밋 d8f5ccd에 있다. 각 문서의 머리에 이전 판의 고정 주소와 이전 판과의 대응표가 있다.

그 밖에 고친 것은 다음과 같다.

| 파일 | 한 일 |
|---|---|
| [20-melete-core.md](/home/jimmy/repos/full-continual-learning/docs/20-melete-core.md) | 재편이 반영된 뒤의 상태, 결정 기록, 열린 항목을 맞췄다 |
| [07-state-and-storage.md](/home/jimmy/repos/full-continual-learning/docs/07-state-and-storage.md), [13-schema-decomposition-and-interference.md](/home/jimmy/repos/full-continual-learning/docs/13-schema-decomposition-and-interference.md), [14-schema-lifecycle-crud-and-joint-paper.md](/home/jimmy/repos/full-continual-learning/docs/14-schema-lifecycle-crud-and-joint-paper.md) | 로드맵을 가리키는 단계 번호와 실험 배치의 문장만 새 로드맵에 맞췄다 |
| [README.md](/home/jimmy/repos/full-continual-learning/README.md) | 문서 목록의 설명과 「로드맵 재편」 절 |
| [catalog.tsv](/home/jimmy/repos/full-continual-learning/references/catalog.tsv) | 조사에서 나온 참고문헌 52행(S171~S209, A76~A88) |
| [2026-11-17-design-review.md](/home/jimmy/repos/full-continual-learning/research/2026-11-17-design-review.md) | 금액 표기만 달러 기호에서 USD로 바꿨다. 수치와 문장은 그대로다 |

## 2. 사용자 결정과 작업 뼈대

**USER (2026-12-02):** D-54(로드맵을 다시 쓴다), D-49(무학습 단계 P0는 추론 시점 비교의 시험대와 Transformer 방식 대조군을 완성하는 단계), D-50(「HOPE에서 시작」은 pretrained 소형 모델에 HOPE의 기제와 Sleep을 얹는 것이 주 경로), CORE-2의 읽기, 로컬 링크의 절대 경로 유지.

**PROPOSAL (작업 뼈대, MD-1202-A~Q):** 아래는 이 작업을 지휘한 agent가 사용자 결정 위에서 정한 뼈대다. 다시 쓴 문서들이 「MD-1202-x」로 가리키는 것이 이 표다. 사용자가 확정한 것이 아니다.

| 번호 | 내용 |
|---|---|
| MD-1202-A | 세 군: Transformer / HOPE(Sleep) / Melete. Melete는 HOPE(Sleep)에 세 기제(schema store, context switch, system 1/2 통합 추론)를 더한 것이다. 각 군은 다음 군의 대조군이다 |
| MD-1202-B | CLI의 이름(가칭): 모델 군은 `--group`, 기반 checkpoint는 `--base`, 군 안의 방식은 `--arm` |
| MD-1202-C | arm의 이름. P0(시험대)의 Transformer 방식 arm은 `base`, `ctx-full`, `ctx-compact`, `rag`, `agent`, `np0`. HOPE 군과 Melete 군의 절제 arm은 `hope-`, `mel-` 접두 |
| MD-1202-D | 시험: TR-1(먼저. TR-1B 추론 시점 비교, TR-1A 배포 전 학습 비교), B Schema(이득의 원인이 schema인지 가른다), TR-2(뒤. ET 사다리). 각 phase의 주 판정은 TR-1이다 |
| MD-1202-E | phase 표: P0(시험대), P1(Melete MVP), P2(system 1/2의 해상도), P3(context switch의 해상도), P4(schema store의 해상도), P5(규모), P6(ET). 세 기제와 Sleep은 모두 P1에 가장 얇게 들어간다 |
| MD-1202-F | 등급과 문구의 보충: P0(시험대)에서 「실제 갱신」은 「실제 LLM 호출과 실제 외부 기억 쓰기」로 읽는다. 「형성」은 경로의 이름이고 「schema가 형성됐다」는 주장은 조작적·인과 증거 전에는 쓰지 않는다 |
| MD-1202-G | P0(시험대)의 정의: 무학습, 실제 frozen LLM, 재는 값 다섯, 분량 3단계 × 과제 4종 × 모델 두 층. 2026-11-18판의 Sleep-NP, 발견 run, ET-3p run, suite S-B·S-C·S-D는 범위에서 뺀다 |
| MD-1202-H | P1의 구성: 소형 pretrained 기반, HOPE(Sleep) 군(재현 수준을 적는다), Melete 군의 세 기제 v0, 사용자 여정 UJ1의 새 단계, TR-1A는 얇게, 범위 절삭 순서 |
| MD-1202-I | 비교의 규칙: Melete의 이득은 같은 기반의 HOPE(Sleep)와 같은 기반의 Transformer 방식에 대해 주장한다. 강한 frozen LLM의 기준선은 참고선이다. 비모수 schema 기억은 대조군이다. 2026-11-18의 대역 교체 원칙(MD-1118-O)은 없앤다 |
| MD-1202-J | 가정의 표시: D-48 (a), D-51 (i), D-52 (a), D-53 (a), D-57 (되묻기 뒤 create)은 사용자가 정하지 않은 가정이다 |
| MD-1202-K | ET 사다리의 phase 대응: ET-0는 P1~P2의 탐색, ET-1은 P3~P4의 탐색, ET-2는 P4의 탐색, ET-3p는 P4, ET-3는 P5의 판정, ET-4는 P6(ET)의 판정 |
| MD-1202-L | 논문: phase마다 1편과 선택 PAPER-0b. PAPER-1이 Ali의 두 질문에 직접 답한다 |
| MD-1202-M | 비용: 방법은 유지. 가격은 2026-11-18 스냅샷 기준. 「PAPER-k 묶음」은 phase k의 실행 행렬과 종료 gate의 readout에 드는 계산 |
| MD-1202-N | 금액 표기: `$` 기호 대신 USD |
| MD-1202-O | 번호: 결정 번호와 P1 작업 번호는 바꾸지 않는다. 새 검증은 V0-18부터, 새 P0 작업은 P0-T22부터, 새 실행 행은 R17부터 잇는다 |
| MD-1202-P | 지역 ID: 문서 안에서만 쓰는 번호에는 전역 접두와 다른 접두를 쓴다 |
| MD-1202-Q | 이전 판의 처리: 다시 쓴 문서는 이전 판의 문장을 겹쳐 남기지 않고 대응표, 변경 기록, 이전 판의 고정 주소를 둔다. 용어는 동화, 조절(찾은 schema의 online update), 형성 |

## 3. 방법

| 단계 | 내용 |
|---|---|
| 지시문과 사전 검토 | 작업 지시문을 쓰고, 앞 맥락을 모르는 검토자에게 읽혀 막힘 10건을 잡은 뒤 고쳤다(읽기 범위, 문서 사이의 경계, 번호를 다시 붙일 때 깨지는 참조 등) |
| 1단계 (병렬) | 조사(HOPE·Sleep의 재현 재료, 시험의 선행 사례, 정보 후보), 로드맵, 무학습 단계 |
| 2단계 (병렬) | 정렬(청사진, 아인슈타인 테스트, 평가, 아키텍처), 논문 계획, 계산 계획. 1단계의 결과를 읽고 썼다 |
| 통합 | 결정 후보에 번호를 붙이고, 조사 기록과 참고문헌을 넣고, 문서 사이의 참조를 맞췄다 |
| 검증 | 문서 검사, 표와 그림의 형식 검사, 공개 안전성 검사, 앞 맥락을 모르는 검토자 둘의 독립 검토와 그 지적의 수정(§6) |

조사는 초록과 공개 페이지 수준이다. 논문 전문을 읽거나 코드를 실행하지 않았다. 기록은 [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md)에 있다.

## 4. 가정과 새 결정

사용자가 아직 정하지 않은 다섯 가지는 추천안을 가정으로 두고 썼다. 가정이 바뀌면 달라지는 곳은 각 문서의 가정 표에 있다.

| 가정 | 내용 |
|---|---|
| D-48 (a) | TR-1이 각 phase의 주 판정이고 ET는 그 뒤에 판정 대상이 된다 |
| D-51 (i) | schema는 context별 low-rank 변화량이다 |
| D-52 (a) | TR-1A는 공통 checkpoint 위의 추가 학습 비교부터 한다 |
| D-53 (a) | e2e 시간은 정보 투입 구간과 과제 구간을 따로 잰다 |
| D-57 | 찾지 못했을 때 되묻기 뒤 사용자의 답이나 추가 경험이 오면 새 schema를 만든다 |

새 결정은 D-55~D-57(기반 크기, 정보의 선택, 되묻기 뒤 create)과 이번 작업에서 나온 후보 D-58~D-77이다(로드맵 5, 무학습 단계 5, 평가 1, 논문 4, 계산 4, 독립 검토 1. 계산 계획이 낸 후보 하나는 D-69에 합쳤다). 정의와 선택지는 [09-roadmap.md](/home/jimmy/repos/full-continual-learning/docs/09-roadmap.md) §10이 가진다. 가칭과 최종 번호의 대응은 [id-map.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/id-map.tsv)에 있다.

## 5. 이 폴더의 파일

| 파일 | 내용 |
|---|---|
| [materials.md](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/materials.md) | 조사 기록: HOPE·Sleep의 재현 재료, 추론 시점 비교와 배포 전 비교의 선행 사례, 「정해진 분량의 정보」의 외부 후보 14개 |
| [id-map.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/id-map.tsv) | 가칭에서 최종 번호로의 대응(참고문헌, 결정) |
| [p0-exec-matrix.tsv](/home/jimmy/repos/full-continual-learning/research/2026-12-02-roadmap-restructure/p0-exec-matrix.tsv) | P0(시험대)의 실행 행렬(ESTIMATE). 열의 뜻은 docs/18 §8.1 |

계산 계획의 입력표와 결과표 16개(`compute-*.tsv`: 가정, P0(시험대)의 합계·arm별·host gate·민감도, phase별 항목과 합계, 기반 크기 비교, 논문별 묶음, 민감도, 2026-11-18판과의 비교, 메모리)도 이 폴더에 있다. 각 파일이 어느 표의 원본인지는 [15-compute-plan.md](/home/jimmy/repos/full-continual-learning/docs/15-compute-plan.md)의 해당 절이 가리킨다.

## 6. 검증

**자동 검사 (독립 검토의 지적을 고친 뒤 다시 돌린 결과).**

| 검사 | 결과 |
|---|---|
| 문서 검사(`python3 -I tools/validate_docs.py`) | 오류 0, 상대 경로 링크 0. 풀리지 않은 참고문헌 ID 10개는 이전부터 있던 「확인 필요」 행이다 |
| 표의 형식 | 바뀐 markdown 16개의 표 357개에서 열 수 불일치 0, 빈 머리 칸 0 |
| 그림 | mermaid 10개 구문 통과 |
| 금액 표기 | 바뀐 문서에 달러 기호가 붙은 금액 0. 수식의 기호는 그대로 두었다 |
| 공개 안전성 | 더해진 4,766줄에서 비공개 경로, 이메일, IP, 키 이름, 임대 상품 식별값, 잔액으로 보이는 수 0건 |

**독립 검토.** 앞 맥락을 모르는 검토자 둘이 읽기 전용으로 봤다. 하나는 사용자 원문과의 충실도, 근거 라벨, phase 규칙을, 다른 하나는 문서 사이의 정합을 봤다.

| 검토 | 반드시 고칠 것 | 고치는 편이 좋은 것 | 사소한 것 | 확인된 것 |
|---|---|---|---|---|
| 원문 충실도, 라벨, phase 규칙 | 0 | 7 | 8 | 「」로 인용한 원문은 한 곳을 빼고 원문 파일과 일치. 핵심 여섯 항목이 로드맵에 빠짐없이 있음. phase마다 데모·넓이와 깊이·보장과 상한·종료 gate·미루는 것이 있음. 논문 초록의 결과 자리는 모두 자리표시자. 승인된 것처럼 쓴 비용 없음 |
| 문서 간 정합 | 0 | 3 | 9 | 절 가리킴 2,056개 가운데 없는 절 0. 실행 행렬 885행의 호출 수와 token 합이 문서와 일치. 계산표 16개와 본문의 수치 일치(반올림 차이만). 결정 번호 D-01~D-76에 중복 없음. 참고문헌 364행에 ID 중복 없음 |

고친 것 가운데 큰 것은 다음과 같다.

| 지적 | 고친 것 |
|---|---|
| 사용자 결정으로 적은 범위가 원문보다 넓었다 | D-49로 사용자에게 물은 문구는 「다 쓰기, compaction, agent」였다. 비모수 schema 기억을 대조군의 「가장 강한 형태」로 넣는 것은 선택지의 문서 문구에만 있었으므로 PROPOSAL로 내렸다. 「P1은 MVP」와 무학습 단계의 관계도 사용자가 따로 정한 것이 아니어서 확인 대기로 고쳤다 |
| 가정이 표시 없이 쓰인 자리가 있었다 | 주 판정의 배정(D-48), 되묻기 뒤의 새 schema(D-57), low-rank 변화량 단위(D-51)에 표시를 더하고, 「문장마다 표시했다」는 말을 「주요 자리에 표시했다」로 낮췄다. 새 결정 후보의 추천안을 기본으로 삼아 쓴 곳도 가정이라고 밝혔다 |
| 사용자가 열어 둔 항목이 로드맵에서 빠졌다 | 형성 때의 판단과 forward pass는 「해보면서 결정」한다는 항목을 로드맵의 핵심 표, P1의 상한, system 1/2 작업에 적었다 |
| 재는 값 다섯의 주인이 흐렸다 | 사용자가 다섯을 든 것은 Transformer 쪽이고 Melete에 대해서는 과제 달성 정도와 e2e time이라는 것, 모든 군에 다섯을 적는 것은 장부의 확장이라는 것을 적었다 |
| host의 종료 gate에는 GPU가 없다 | P1의 상한에 host gate에서 보이는 내리기·올리기의 뜻과, GPU 메모리에서 DRAM으로 내리는 측정은 GPU가 있는 장치에서만 한다는 것을 적었다 |
| P1의 범위가 「가장 얇은 MVP」에 비해 크다 | P1 안에서 가장 얇은 경로를 먼저 끝까지 통과시키는 순서를 적고, 범위를 처음부터 줄일지를 새 결정 D-77로 올렸다 |
| 조사 기록의 표가 가번호를 썼다 | 조사 기록의 번호를 참고문헌 목록의 최종 ID로 바꿨다 |
| 옛 단계 번호와 옛 배치가 남은 곳 | 청사진의 U07 행, 상태 문서의 source 삭제 단계 번호, 선택 논문의 자리, 결정 표의 비용 칸을 새 로드맵과 새 계산에 맞췄다 |

고치지 않고 둔 것: 무학습 단계 문서의 작업 표에 있는 「담당」 열(이전 판부터 있던 계획 항목이다), 조사 기록의 지역 번호(WRM, WRP, WRD, WRL).

**한계.** 독립 검토 뒤의 수정은 자동 검사만 다시 돌렸고 독립 검토를 다시 받지 않았다. 검토자가 읽지 못했다고 밝힌 범위는 청사진의 feature 상세와 아인슈타인 테스트의 stream 설계 본문, 계산 가정표 50행 가운데 본문에 이름이 없는 20행이다. 조사한 논문과 저장소의 실제 내용은 확인하지 않았다(제목 대조만 했다).

## 7. 이 작업으로 성립하지 않는 것 (NOT RUN)

어떤 기제도 구현하지 않았고 어떤 시험도 돌리지 않았다. HOPE와 Sleep의 구현을 내려받거나 실행하지 않았다. 다시 쓴 phase 정의, 시험의 배정, arm과 작업의 이름, 규모와 비용은 계획이며 사용자가 승인한 것은 D-54, D-49, D-50뿐이다.

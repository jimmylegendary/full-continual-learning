"""용어표, 혼동 금지 항목, 이 계약이 다루지 않는 시계의 자료와 그 평문.

뜻은 근거의 문서에서 왔다. 문서끼리 다르게 쓰는 곳은 어느 쪽이 맞다고 고르지 않고 `differs`에 두
쪽을 함께 적는다. 문서에 없는 것은 「이 계약이 정한 것」이나 「이 계약은」이라고 적는다.

    python -m fcl.model.contracts.terms

은 같은 자료를 평문으로 낸다. 항목마다 거부하는 시험이 있는지는 tests/p1/contract가 대조한다.
"""

from __future__ import annotations

from dataclasses import dataclass

_D07 = "docs/07-state-and-storage.md"
_D09 = "docs/09-roadmap.md"
_D16 = "docs/16-ideal-blueprint.md"
_D18 = "docs/18-poc-nonparametric.md"
_D20 = "docs/20-melete-core.md"
_D21 = "docs/21-p1-melete-mvp.md"
_D22 = "docs/22-p0-p1-contract.md"
_CLOCK = "fcl/contracts/clock.py"


@dataclass(frozen=True)
class Term:
    """낱말 하나. `code`는 시험대의 어휘에 있는 이름이고 짝이 없으면 None이다."""

    name: str
    code: str | None
    meaning: str
    sources: tuple[tuple[str, str], ...]  # (저장소 기준 경로, 절)
    differs: str | None = None  # 문서나 코드가 서로 다르게 쓰는 곳. 없으면 None


@dataclass(frozen=True)
class Confusion:
    """섞으면 안 되는 둘과, 섞은 입력을 막는 검사.

    `refused_by`는 이 패키지의 모듈과 이름이다. `clocks.elapsed_ms`는 시험대의 함수를 `clocks`가
    가져다 쓰는 것이다. `resend-not-root`는 거부가 아니라 같은 root를 돌려주는 것으로 막는다.
    """

    name: str
    left: str
    right: str
    sources: tuple[tuple[str, str], ...]
    refused_by: tuple[str, ...]


# --- 용어 ---------------------------------------------------------------------------

TERMS = (
    Term(
        "schema",
        None,
        "context별로 떼어 저장한 빠른 가지의 변화량(A와 B). 한 번에 하나만 활성 slot에 올린다.",
        (
            (_D21, "3.4절"),
            (_D20, "2절(CORE-4)"),
            (_D20, "6.3절"),
            (_D20, "9절(「P1 상세 계획이 원문과 다르게 가는 점」)"),
            (_D21, "1.5절"),
        ),
        "docs/20의 CORE-4는 「추론할 때 활성화되는 weight를 어떤 방식으로 모아」 정의한다고 하고 "
        "모으는 방식을 정하지 않는다. docs/20 6.3절이 후보 셋 가운데 (i) context별 변화량을 "
        "추천하고(D-51, 대기), docs/21 3.4절은 그 추천안을 A와 B의 변화량으로 구체화한 가정이다. "
        "docs/20 9절은 첫 판의 store 단위가 context라 구조가 같은 context를 한 schema로 묶지 "
        "못한다고 적는다. schema를 구조를 공유하는 경험의 단위로 읽는 것은 docs/21 1.5절의 "
        "읽기이고, 그 읽기로는 이 점이 원문과 다르게 가는 곳이다.",
    ),
    Term(
        "schema store",
        None,
        "schema를 두고 늘리고 내리고 다시 가져다 쓰는 곳. 항목은 지우지 않고 세 층 사이를 옮긴다.",
        ((_D20, "2절(CORE-4)"), (_D20, "3절"), (_D21, "3.4절")),
    ),
    Term(
        "context switch",
        None,
        "주어진 context에 맞는 schema를 찾고 동화, 조절, 형성 가운데 하나로 가는 과정.",
        ((_D20, "2절(CORE-5)"), (_D20, "3절")),
    ),
    Term(
        "동화",
        "assimilate",
        "맞는 schema를 찾았고 더할 정보가 없다. schema를 그대로 써서 추론한다.",
        (
            (_D20, "2절(CORE-5)"),
            (_D20, "3절"),
            (_D21, "3.2절"),
            (_D21, "3.4절"),
            (_D21, "3.5절"),
            (_D21, "3.9절"),
        ),
        "docs/21 3.5절의 의사코드에서 동화는 「쓰지 않는다. 사용 횟수만 센다」이다. docs/21 "
        "3.4절의 commit 문장(「쓰기가 끝나면 key를 지수 평균으로 갱신하고」)과 3.5절 의사코드의 "
        "commit 줄(「key 지수 평균, μ·σ 갱신, 이름 집합, 계보와 hash, 내리기 규칙」)은 동화, "
        "조절, 형성 가운데 어느 경우의 일인지 적지 않는다. 3.9절의 흐름도는 동화의 세 갈래를 모두 "
        "commit으로 잇는다. docs/21 3.5절은 공고화 표시가 있는 1순위 후보를 slot에 올리지 않은 채 "
        "동화로 판정할 수 있다(LD-16). 절제 arm `mel-alwayswrite`는 동화에서도 쓴다(docs/21 "
        "3.2절).",
    ),
    Term(
        "조절",
        "accommodate",
        "맞는 schema를 찾았고 더할 정보가 있다. 그 schema를 online update한다.",
        (
            (_D20, "2절(CORE-5)"),
            (_D20, "3절"),
            (_D21, "3.5절"),
            (_D18, "3.9절"),
        ),
        "docs/21 3.5절은 1순위가 공고화 항목이고 정합 f ≥ τ_f인데 slot 비움으로 설명되지 않고 "
        "다른 후보도 기준을 채우지 못하면, 그 항목이 아니라 새로 만든 자식 항목에 조절로 "
        "쓴다(LD-17). docs/18 3.9절의 질문 표지 accommodate는 둘이다: 답할 수 있는 「질문 안의 새 "
        "정보와 schema로 답이 정해진다」와 답할 수 없는 「schema는 맞지만 필요한 정보가 없다」. "
        "둘 다 조각의 조절(그 schema를 online update한다)과 다른 뜻이다.",
    ),
    Term(
        "형성",
        "form",
        "맞는 schema를 찾지 못했다. 잘 모른다고 밝히고, 가장 비슷한 schema로 추론해 되묻고, "
        "학습할 기회를 얻어 새 schema를 만든다.",
        ((_D20, "2절(CORE-5)"), (_D20, "3절"), (_D21, "3.5절")),
        "되묻기 뒤에 새 schema를 만든다는 순서는 docs/20 3절의 제안(PROPOSAL)이다. docs/21 "
        "3.5절은 사용자의 답이 없어도 대기 버퍼가 차거나 투입이 끝나면 새 항목을 만든다. 추정에 "
        "임시로 올리는 가장 비슷한 항목이 공고화 항목이거나 없으면 slot을 비우고 추정한다(store가 "
        "빈 세계의 첫 조각은 LD-15). `mel-nostore`에는 새 항목을 만들 곳이 없어 형성은 되묻기 "
        "응답과 그 하나의 state에 n_f step 쓰기다.",
    ),
    Term(
        "되묻기",
        None,
        "형성에서 내는 응답. 잘 모른다는 표시, 가장 비슷한 schema에 근거한 추정, 확인 질문의 세 "
        "요소를 갖는다.",
        ((_D20, "2절(CORE-5)"), (_D09, "5절 P1의 「성립하는 보장」 (10)"), (_D21, "3.5절")),
        "docs/09의 보장 (10)은 판정이 형성일 때의 응답이 세 요소를 갖는다고 하고, docs/21 3.5절은 "
        "세 요소의 응답을 새 대기 버퍼를 연 조각에서 한 번만 낸다(LD-18. 같은 대기 context에 붙는 "
        "뒤의 조각에서는 내지 않는다). docs/21 3.5절의 질문 경로에도 되묻기가 있다: 「S가 "
        "비었거나 f_q < τ_f^q 이면: 되묻기」(LD-20), 「가장 큰 a도 τ_a 아래면: 세 요소의 "
        "응답」(LD-3).",
    ),
    Term(
        "정답 표지",
        None,
        "생성기가 조각과 질문에 붙이는 평가자의 표지. 학습자의 판정의 정답이라고 말할 수 없다.",
        ((_D18, "3.9절"),),
        "단위가 둘이다: schema 단위(규칙표 기준)와 context 단위(context 기준). 같은 조각의 표지가 "
        "둘에서 다를 수 있다.",
    ),
    Term(
        "활성 slot",
        None,
        "schema 하나의 변화량을 복사해 올려 추론과 쓰기에 쓰는 자리. 하나뿐이다.",
        ((_D21, "3.4절"), (_D21, "3.5절")),
    ),
    Term(
        "올리기",
        None,
        "텐서를 활성 slot에 복사하는 일. 기반 가중치에 합치지 않는다.",
        ((_D21, "3.4절"),),
        "docs/21의 CLI 표는 내린 항목을 다시 상주로 가져오는 일(`fcl store load`)도 올리기라고 "
        "부른다. 이 계약은 뒤의 것을 「층 이동」이라고 부른다.",
    ),
    Term(
        "층 이동",
        None,
        "항목을 상주, 내린 것, 보관 사이에서 옮기는 일. 옮겨도 항목의 version과 내용 hash가 "
        "그대로다(이 계약이 정한 것).",
        ((_D21, "3.4절"), (_D21, "2.2절(MP-L0-2: 왕복 뒤 텐서 bytes의 hash와 출력이 같다)")),
        "docs/21 2.2절의 MP-L0-2가 보는 것은 왕복(상주, 내린 것, 보관, 다시 상주) 뒤 텐서 bytes의 "
        "hash와 같은 질문의 출력이 같다는 것이다. 옮길 때마다 항목의 version과 내용 hash(docs/21 "
        "3.4절: 텐서 bytes를 포함한다)가 그대로라는 문장은 문서에 없고 이 계약이 정한 것이다.",
    ),
    Term(
        "상주",
        "resident",
        "runtime의 활성 영역에 있는 항목의 층.",
        ((_D21, "3.4절"),),
        "docs/20 6.5절은 상주를 GPU라고 적는다. docs/21은 GPU가 없는 gate에서 runtime 프로세스 "
        "안의 활성 영역이라고 한다(가정).",
    ),
    Term(
        "내린 것",
        "lowered",
        "활성 영역 밖의 host 메모리에 있는 항목의 층.",
        ((_D21, "3.4절"),),
    ),
    Term(
        "보관",
        "archived",
        "디스크에 있는 항목의 층.",
        ((_D21, "3.4절"),),
    ),
    Term(
        "Sleep",
        None,
        "store 항목(store가 있는 Melete 군)이나 빠른 상태(HOPE 군과 store가 없는 `mel-nostore`)를 "
        "teacher로 두고, 그것을 올리지 않은 student에 느린 수준의 low-rank expert를 더해 증류하는 "
        "일. store는 지우지 않는다.",
        ((_D21, "3.7절"), (_D21, "3.2절(표의 Sleep 행)")),
        "docs/21 3.7절의 요약은 teacher를 「store 항목(Melete)이나 빠른 상태(HOPE)」로 적고, "
        "3.2절의 표는 `mel-nostore`의 Sleep을 `hope`와 같다(빠른 상태를 증류하고 비운다)고 "
        "적는다. 뒤처리가 군마다 다르다: `hope`와 `mel-nostore`는 Sleep 뒤 빠른 상태를 비우고 "
        "`mel-full`은 항목을 남기고 공고화 표시를 단다. 장부의 구간 이름 \"sleep\"은 그 일이 돈 "
        "시간 구간이다.",
    ),
    Term(
        "공고화 표시",
        None,
        "Sleep 뒤의 항목에 다는 표시(Sleep version). 표시가 있는 항목은 읽기 전용이다.",
        ((_D21, "3.4절(계보의 「Sleep version과 공고화 표시」)"), (_D21, "3.7절의 「뒤처리」")),
        "그 표시를 그 state의 계보에서 끝난 Sleep의 번호(1부터)로 적는 것은 이 계약이 정한 것이다.",
    ),
    Term(
        "경험",
        None,
        "외부에서 받은 서로 다른 관측의 수. 같은 조각을 다시 읽어도 늘지 않는다.",
        (
            (_D07, "1절"),
            (_D18, "5.3절의 「외부 고유 경험 N」"),
            ("fcl/runtime/source_ledger.py", "모듈 설명"),
        ),
        "docs/07은 사용자의 정정도 출처로 든다. 시험대의 source ledger는 교체가 받은 수를 늘리지 "
        "않는다.",
    ),
    Term(
        "root",
        None,
        "관측 하나의 출처. 조각의 piece_id와 글의 내용 hash로 가리킨다.",
        (
            (_D07, "1절"),
            (_D18, "2.1절"),
            (_D18, "2.3절"),
            ("fcl/contracts/canon.py", "root_id"),
            ("fcl/model/fast/store.py", "CALLER_KEYS"),
            ("fcl/runtime/state_store.py", "모듈 설명(bundle manifest v0의 표)"),
        ),
        "fcl/model/fast/store.py의 source_root_ids는 쓴 조각 id의 목록이고, 시험대의 "
        "저장본(fcl/runtime/state_store.py)의 source_root_ids는 지금 유효한 조각의 root ID(내용 "
        "hash)의 목록이다.",
    ),
    Term(
        "재전송",
        None,
        "이미 받은 것과 piece_id와 글이 같은 입력을 다시 받는 일. 같은 root이고 경험이 늘지 않는다.",
        (
            (_D09, "5절 P1의 P1-T01"),
            (_D09, "5절 P1의 「성립하는 보장」 (1)"),
            ("fcl/contracts/canon.py", "root_id"),
        ),
    ),
    Term(
        "token 위치",
        None,
        "실제 token sequence에서의 위치. recursion이 올라도 늘지 않는다.",
        ((_D07, "1절"), (_D07, "3절")),
        "sequence가 요청 하나인지 이어지는 것인지는 문서에 없다. 이 계약은 sequence id를 함께 "
        "적는다.",
    ),
    Term(
        "recursion index",
        None,
        "같은 관측에 대한 내부 계산의 깊이. 0에서 시작하고 한 번 더 계산할 때마다 1 오른다.",
        (
            (_D07, "1절"),
            (_D07, "3절"),
            (_D16, "5절의 FL-2"),
            (_D16, "5절의 FL-3"),
            (_D20, "4절"),
            (_D21, "3.2절"),
            (_D21, "4.3절"),
        ),
        "같은 글자 r이 두 뜻으로 쓰인다. docs/20 4절은 controller에 r=1과 r=2를 적고, docs/21 "
        "3.2절과 4.3절은 loop 창에 r = 1을 적는다. 그 r을 core를 적용한 횟수로 읽으면 r = index + "
        "1이다(이 대응은 문서에 문장이 없고 이 계약의 읽기다). docs/07 3절과 docs/16 5절(FL-2)의 "
        "「재개 위치(token position t, recursion index r)」의 r은 index 그대로다.",
    ),
    Term(
        "optimizer step",
        None,
        "실제로 한 update의 수. forward의 수가 아니다.",
        ((_D07, "1절"),),
        "docs/09는 write 수와 optimizer step을 따로 든다. 이 계약은 조각 쓰기와 Sleep 안의 update를 "
        "한 시계로 세고, 종류는 장부의 write 행이 나눈다.",
    ),
    Term(
        "sleep 시계",
        None,
        "이 state의 계보에서 끝난 Sleep의 횟수.",
        ((_D09, "5절 P1의 「성립하는 보장」 (2)와 P1-T01"), (_D21, "3.7절")),
        "뜻은 이 계약이 정한 것이다. 시계의 목록이 문서마다 다르다: docs/07 1절의 표에는 sleep 행이 "
        "없고 level clock이 있다. docs/09 2절의 그림은 level과 sleep을 함께 적는다. docs/16 "
        "2.4절은 level을 들고 sleep을 들지 않는다. docs/09 5절 P1의 보장 (2)와 docs/21 9.1절의 "
        "작업 표는 sleep을 들고 level을 들지 않는다.",
    ),
    Term(
        "wall time",
        None,
        "실제로 걸린 시간. 단조 시계로 재고, 단조 값은 한 프로세스의 것끼리만 뺀다.",
        ((_D07, "1절"), (_D18, "5.1절(e2e 시간의 행)"), (_CLOCK, "모듈 설명")),
    ),
    Term(
        "관측",
        "observed",
        "사용자가 넣은 조각. 근거 root로 세는 것은 이것뿐이다.",
        ((_D07, "2절"), (_D18, "7.1절(V0-24)")),
    ),
    Term(
        "파생",
        "derived",
        "관측도 생성도 아닌 표시. 검색 색인, agent 작업 디렉터리의 구조, 사례 record에 붙는다.",
        ((_D18, "2.3절의 저장 단위 표"), (_D07, "7절(「증거 계보와 색인 재구축」의 제안 문단)")),
        "정의한 문장이 없고 표의 쓰임뿐이다. docs/07의 증거 계보 제안은 「파생 해석·교훈」을 "
        "generated로 적는다.",
    ),
    Term(
        "생성",
        "generated",
        "모델이 만든 글(요약, 노트, 추상화 문장). 학습 신호로 쓸 수 있지만 관측으로 올리지 않고 "
        "독립 근거로 세지 않는다.",
        ((_D07, "2절"), (_D18, "7.1절(V0-24)")),
    ),
    Term(
        "replay",
        None,
        "이미 받은 조각을 다시 읽는 일. 새 경험이 아니다.",
        ((_D16, "2.4절"), (_D21, "3.7절"), (_D09, "5절 P1의 「성립하는 보장」 (2)와 (5)")),
        "docs/21 3.7절은 replay를 Sleep의 자료와 대조군 `replay-only`의 학습에 쓴다. 이 계약의 "
        "원인 replay는 Sleep 안인지를 묻지 않는다(받아 둔 조각의 다시 읽기). docs/09 5절 P1의 "
        "보장 (5)가 말하는 「재생」(그 source 없이 같은 순서로 다시 만든 state)은 삭제 동등 "
        "검사의 말이고, 이 계약은 그것을 원인 replay로 정하지 않았다.",
    ),
)

# --- 혼동 금지 항목 --------------------------------------------------------------------

CONFUSIONS = (
    # 전이로 거부하는 것
    Confusion(
        "loop-not-experience",
        "같은 입력의 내부 계산",
        "새 경험",
        ((_D07, "1절"),),
        ("clocks.check_transition",),
    ),
    Confusion(
        "replay-not-experience",
        "replay나 Sleep",
        "새 경험",
        ((_D16, "2.4절"), (_D09, "5절 P1의 「성립하는 보장」 (2)")),
        ("clocks.check_transition",),
    ),
    Confusion(
        "loop-not-token",
        "recursion이 오르는 것",
        "token 위치가 움직이는 것(수가 늘거나 sequence id가 바뀜)",
        ((_D07, "1절"), (_D07, "3절")),
        ("clocks.check_transition",),
    ),
    Confusion(
        "recursion-not-observation",
        "recursion의 깊이",
        "관측 횟수",
        ((_D07, "1절"),),
        ("clocks.check_transition", "clocks.Clocks"),
    ),
    Confusion(
        "forward-not-optimizer",
        "update 없는 forward",
        "optimizer step",
        ((_D07, "1절"),),
        ("clocks.check_transition",),
    ),
    Confusion(
        "optimizer-not-sleep",
        "update 한 번(optimizer step)",
        "Sleep 한 번이 끝난 것(sleep 시계)",
        ((_D21, "3.7절"),),
        ("clocks.check_transition",),
    ),
    # 값과 기록에서 거부하는 것
    Confusion(
        "wall-not-count",
        "시간",
        "loop 수나 다른 수",
        ((_D07, "1절"),),
        ("clocks.Clocks", "clocks.ticks"),
    ),
    Confusion(
        "wall-across-processes",
        "한 프로세스의 단조 시계의 점",
        "clock_id가 다르거나 거꾸로 간 점(resume만 clock_id가 달라야 하고 그때는 단조 값이 작아도 "
        "된다)",
        ((_D22, "3절의 C3"), (_CLOCK, "모듈 설명")),
        ("clocks.check_transition", "clocks.elapsed_ms"),
    ),
    Confusion(
        "token-position-not-cost",
        "한 sequence에서의 token 위치",
        "장부의 token 합 같은 맨 정수나 다른 sequence의 위치",
        ((_D07, "1절"),),
        ("clocks.ticks", "clocks.Clocks"),
    ),
    Confusion(
        "layer-not-version",
        "store 층을 옮기는 것",
        "항목의 version이나 내용 hash가 바뀌는 것",
        ((_D21, "3.4절"),),
        ("placement.check_move",),
    ),
    Confusion(
        "layer-not-active",
        "store 층",
        "활성 slot에 올라 있음",
        ((_D21, "3.4절"),),
        ("placement.Placement",),
    ),
    Confusion(
        "consolidation-not-future",
        "항목의 공고화 표시",
        "지금의 sleep 시계보다 뒤의 번호",
        ((_D21, "3.7절"),),
        ("placement.check_consolidation",),
    ),
    # source와 root의 규칙에서 거부하는 것
    Confusion(
        "resend-not-root",
        "같은 입력의 재전송",
        "새 root",
        ((_D07, "1절"), (_D09, "5절 P1의 P1-T01")),
        ("source.Evidence.receive",),
    ),
    Confusion(
        "same-id-not-same-root",
        "piece_id가 같고 글이 다른 조각",
        "먼저 받은 조각과 같은 root",
        ((_D07, "8절"),),
        ("source.Evidence.receive",),
    ),
    Confusion(
        "generated-not-observed",
        "모델이 만든 글이나 파생물",
        "관측 root",
        ((_D07, "2절"), (_D18, "7.1절(V0-24)")),
        ("source.Evidence.receive",),
    ),
    Confusion(
        "internal-not-evidence",
        "observe가 아닌 원인에서 근거 목록에 더하거나 바꾼 root(check_evidence가 막는다)와, "
        "replay 자료나 생성물의 계보에 적은 받은 적 없는 root(check_used_roots가 막는다)",
        "근거 root",
        ((_D09, "5절 P1의 P1-T01"),),
        ("source.check_evidence", "source.check_used_roots"),
    ),
)

# docs/07-state-and-storage.md 1절의 표에서 다루지 않는 행과 까닭.
LEFT_OUT = (
    (
        "level clock",
        "CMS 기억마다의 주기다. P1의 기본 구성에 중간 수준 가지가 없고, docs/21 9.1절의 계약 작업이 "
        "드는 시계 여섯에 없다.",
    ),
    (
        "schema version",
        "금지하는 혼동이 「항상 최신이 가장 적합함」이다. 고르는 규칙의 문제라 타입으로 거부할 "
        "입력이 없다.",
    ),
    (
        "parameter/representation version",
        "금지하는 혼동이 「shape가 같으면 호환됨」이다. 시험대의 REVISION_MISMATCH와 뒤의 상태 "
        "계약이 맡는다.",
    ),
)

# --- 평문 ---------------------------------------------------------------------------

_ASSUMPTION = (
    "e2e 시간은 정보 투입 구간과 과제 구간을 따로 잰다(D-53의 추천안 (a), 대기). 시험대의 시계가 "
    "이미 구간마다 따로 잰다. 이 계약은 구간을 새로 만들지 않고, 이것을 확정된 것으로 쓰지 않는다."
)
_DECIDED = (
    "원인마다 움직이는 시계의 표",
    "sleep 시계는 그 state의 계보에서 끝난 Sleep의 횟수다",
    "공고화 표시를 그 Sleep의 번호로 적는다",
    "요청 도중 갱신한 뒤의 다시 읽기를 새 sequence로 시작한다",
    "token 위치에 sequence id를 함께 적는다",
    "층 이동에서 version과 내용 hash가 그대로다",
    "optimizer 시계 하나로 모든 update를 센다",
)


def _sources(sources: tuple[tuple[str, str], ...]) -> str:
    return "; ".join(f"{path} {section}" for path, section in sources)


def render() -> str:
    """용어, 혼동 금지 항목, 다루지 않은 것의 평문. 같은 자료면 늘 같은 글이다."""
    lines = [
        "용어표와 혼동 금지 항목",
        "",
        "사용자의 확정 전인 가정이 하나 들어 있다.",
        f"- {_ASSUMPTION}",
        "용어가 기대는 문서 쪽의 가정은 그 용어의 「차이」에 적었다.",
        "",
        "이 계약이 정한 것(문서에 없다). 모듈 하나에만 걸리는 것은 그 모듈의 글머리에 있다.",
        *(f"- {item}" for item in _DECIDED),
        "",
        f"용어 {len(TERMS)}개",
    ]
    for number, term in enumerate(TERMS, 1):
        lines += [
            "",
            f"{number}. {term.name}",
            f"   코드 이름: {term.code or '없음'}",
            f"   뜻: {term.meaning}",
            f"   근거: {_sources(term.sources)}",
            f"   차이: {term.differs or '없음'}",
        ]
    lines += ["", f"혼동 금지 항목 {len(CONFUSIONS)}개"]
    for number, item in enumerate(CONFUSIONS, 1):
        lines += [
            "",
            f"{number}. {item.name}",
            f"   섞지 않는 둘: {item.left} / {item.right}",
            f"   근거: {_sources(item.sources)}",
            f"   막는 검사: {', '.join(item.refused_by)}",
        ]
    lines += ["", f"다루지 않은 것 {len(LEFT_OUT)}개({_D07} 1절의 표에 있는 행)", ""]
    lines += [f"- {name}: {reason}" for name, reason in LEFT_OUT]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")

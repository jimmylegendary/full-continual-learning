"""기능 보존 시험(MP-L0-1 ~ MP-L0-9)의 목록(docs/21-p1-melete-mvp.md 2.2절의 표 「L0 동작」, 8.3절 표 (나)).

기제를 붙였을 때 있던 기능이 깨지지 않았는지를 보는 아홉 시험이다. 여기에는 무엇을 하고, 무엇을 재고,
어느 arm이 대상이고, 그 값이 어느 기록의 어느 칸에 있는지만 있다. 시험을 돌리는 코드는 없고 결과를
적는 길도 없다: `status`는 "NOT RUN"만 받는다.

- 하는 일, 재는 것, 통과의 글은 문서의 「개입 또는 시험」, 「지표」, 「통과의 형식」 칸에서 옮겼다.
  문서의 글을 이 계약이 어떻게 읽는지는 `note`에 적는다.
- 자리(`Place`)는 있는 칸만 받는다. 아직 자리가 없는 것은 `no_place`에 적는다.

    python -m fcl.model.contracts.l0

은 같은 자료를 평문으로 낸다. 문서에 없어 이 계약이 정한 것, 문서의 차이, 한계가 거기 있다
(`_DECIDED`, `_DIFFERENCES`, `_LIMITS`).

가정: schema는 context별 low-rank 변화량이다(D-51의 추천안). 찾지 못했을 때 되묻고, 답이나 조각
몇 개가 모이면 새 schema를 만든다(D-57의 추천안 (a)). P1을 P1a와 P1b로 나눈다(D-77의 추천안 (c)).
"""

from __future__ import annotations

import dataclasses
import itertools
from collections.abc import Mapping
from dataclasses import dataclass

from fcl.contracts.errors import FormatError
from fcl.contracts.ledger import ROW_COLUMNS
from fcl.contracts.scoring import PREDICTIONS_FILE, RESULT_FILE, Prediction
from fcl.model.contracts.records import RECORD_FIELDS, RECORDS_FILE

_D21 = "docs/21-p1-melete-mvp.md"

# --- 재는 자리 ------------------------------------------------------------------------

_METRICS = "metrics.jsonl"
_CALLS = "outputs/calls.jsonl"
_REASKS = "outputs/reasks.jsonl"
_EVENTS = "events.jsonl"

# 파일 → {종류: 칸의 이름}. 종류가 없는 파일은 None이다. 값이 None이면 이름을 견주지 않는다: 그 이름의
# 정의가 fcl/runtime에 있거나(calls, events) 칸을 돌려주는 공개 이름이 없다(result).
_COLUMNS: Mapping[str, Mapping[str | None, tuple[str, ...] | None]] = {
    _METRICS: ROW_COLUMNS,
    _CALLS: {None: None},
    _REASKS: {None: ("item_id", "tier", "ask_index", "state_digest", "answer")},
    PREDICTIONS_FILE: {None: tuple(field.name for field in dataclasses.fields(Prediction))},
    _EVENTS: {None: None},
    RESULT_FILE: {None: None},
    RECORDS_FILE: RECORD_FIELDS,
}


@dataclass(frozen=True)
class Place:
    """값이 있는 자리 하나. 없는 자리면 BAD_REQUEST.

    `kind`는 metrics.jsonl의 행의 종류나 model_records.jsonl의 기록의 종류이고 다른 파일에서는 None이다.
    events.jsonl의 `field`는 이벤트의 이름이다.
    """

    file: str
    kind: str | None
    field: str

    def __post_init__(self):
        if self.file not in tuple(_COLUMNS):
            raise FormatError(f"place: file is not one of {', '.join(_COLUMNS)}")
        kinds = _COLUMNS[self.file]
        if self.kind not in tuple(kinds):
            raise FormatError(f"place: {self.file} has no kind {self.kind!r}")
        names = kinds[self.kind]
        if not isinstance(self.field, str) or not self.field:
            raise FormatError(f"place: field of {self.file} is not a non-empty string")
        if names is not None and self.field not in names:
            raise FormatError(f"place: {self._name()} is not a column of {self.file}")

    def _name(self) -> str:
        return self.field if self.kind is None else f"{self.kind}.{self.field}"


def _places(file: str, *names: str) -> tuple[Place, ...]:
    """`종류.칸`이나 `칸`으로 적은 이름들의 자리."""
    split = (name.rpartition(".") for name in names)
    return tuple(Place(file, kind or None, field) for kind, _, field in split)


# --- 목록 ---------------------------------------------------------------------------

_NOT_RUN = "NOT RUN"  # `scoring.RESULT_STATUSES`의 이름


@dataclass(frozen=True)
class L0Test:
    """기능 보존 시험 하나. 결과를 적는 곳이 아니다."""

    name: str
    does: str  # 문서의 「개입 또는 시험」 칸
    measures: str  # 문서의 「지표」 칸
    passes: str  # 문서의 「통과의 형식」 칸
    p1a_arms: tuple[str, ...]  # P1a의 대상
    later_arms: str  # P1b에서 더하는 arm
    p1a_condition: bool  # P1a의 통과 조건인가
    places: tuple[Place, ...]
    no_place: tuple[str, ...]  # 재야 하는데 아직 적는 칸이 없는 것
    note: str  # 문서의 글을 이 계약이 읽는 법. 없으면 빈 글
    status: str = _NOT_RUN

    def __post_init__(self):
        if self.status != _NOT_RUN:
            raise FormatError(f"L0 test: status is only {_NOT_RUN}, this list holds no results")


L0_TESTS = (
    L0Test(
        name="MP-L0-1",
        does="빠른 가지(B = 0)와 선택 구성요소를 붙인 직후, slot을 비운 출력을 기반과 비교한다",
        measures="출력 log-prob의 최대 차이, greedy token 일치",
        passes="형식 C: 같은 장치에서 허용오차(§7.6) 안",
        p1a_arms=("hope", "mel-full"),
        later_arms="나머지 학습 군 arm",
        p1a_condition=True,
        places=(
            *_places(_CALLS, "ll_sum", "token_ids", "top_logprobs"),
            *_places(PREDICTIONS_FILE, "raw_text"),
        ),
        no_place=(
            "어휘 전체의 log-prob. top_logprobs에 있는 것은 위치마다 상위 다섯의 [id, log-prob]이고 "
            "첫 것이 고른 token의 것이다",
        ),
        note="",
    ),
    L0Test(
        name="MP-L0-2",
        does="내리기에서 올리기까지 왕복(상주, 내린 것, 보관, 다시 상주)",
        measures="텐서 bytes hash, 같은 질문의 출력, 층별 적재 지연",
        passes="형식 C: hash와 출력이 같다. 지연은 기록만",
        p1a_arms=("mel-full",),
        later_arms="없음",
        p1a_condition=True,
        places=(
            *_places(_METRICS, "store.source", "store.target", "store.wall_ms"),
            *_places(RECORDS_FILE, "store.content_sha256"),
            *_places(PREDICTIONS_FILE, "raw_text"),
            *_places(_REASKS, "ask_index", "answer"),
            *_places(_CALLS, "token_ids", "ll_sum"),
        ),
        no_place=(),
        note="",
    ),
    L0Test(
        name="MP-L0-3",
        does="투입, 내리기, Sleep, source 철회 전후의 항목 수와 원장 hash chain",
        measures="항목 수, 보관 층을 포함한 전체 bytes, chain 검증",
        passes="형식 C(보존의 검사): 같은 실행의 앞뒤를 견주어 항목 수와 bytes가 줄지 않고 chain이 "
        "검증된다. 철회된 항목과 그 계보(`parent_versions`, `source_root_ids`)는 철회 표시로 남고 "
        "후보 검색에서 빠진다. 이 값들은 「그 source 없이 재생한 결과」와 견주지 않는다. "
        "재생과 견주는 범위는 §8.3의 표 (다)다(PROPOSAL)",
        p1a_arms=("mel-full",),
        later_arms="없음",
        p1a_condition=True,
        places=(
            *_places(_METRICS, "state.index_items", "state.store_bytes"),
            *_places(RECORDS_FILE, "piece.writes", "feed-end.writes", "store.item_id", "store.version",
                     "store.source", "store.target", "store.content_sha256"),
        ),
        no_place=(
            "철회 표시",
            "한 실행 안에서 철회 앞뒤로 항목의 계보를 잇는 사슬. run 사이의 사슬은 따로 있다: "
            "ledger.tsv의 prev_row_sha256이고 fcl/contracts/ledger.py의 verify_ledger가 본다",
            "철회 뒤 검색에 남은 후보 목록",
            "감쇠가 닿는 전역 상태",
            "Sleep 직후의 state version",
        ),
        note="",
    ),
    L0Test(
        name="MP-L0-4",
        does="항목 A를 조절한 뒤 다른 항목과 전역 상태를 검사한다. 공고화 항목 위의 조절이 자식 "
        "항목으로 가는지 본다",
        measures="다른 항목과 공고화 항목의 텐서 hash, key, 통계, optimizer moment, 감쇠가 닿는 상태",
        passes="형식 C: 올린 항목 밖은 byte 단위로 같다. 공고화 항목은 쓰이지 않는다",
        p1a_arms=("mel-full",),
        later_arms="없음",
        p1a_condition=True,
        places=_places(RECORDS_FILE, "store.content_sha256"),
        no_place=("항목마다의 key, 통계, optimizer moment의 hash",),
        note="",
    ),
    L0Test(
        name="MP-L0-5",
        does="같은 입력과 같은 state로 두 번 판정한다. runtime에서 oracle 경로를 열어 본다",
        measures="경우의 일치, trace 필드(경우, f, G, z, 후보 순위, 올린 항목, 대기 context, 임계 "
        "버전, FLOPs)의 완비, 판정 입력의 출처",
        passes="형식 C: 일치 100%, 빠진 필드 0, oracle 접근 0. 고유명 추출기와 문단 나누기도 learner "
        "파일만 읽는다",
        p1a_arms=("mel-full",),
        later_arms="나머지 mel- arm",
        p1a_condition=True,
        places=(
            *_places(RECORDS_FILE, "piece.judged"),
            *_places(_EVENTS, "oracle-blocked"),
        ),
        no_place=("판정 입력의 출처. oracle-blocked는 oracle 경로를 열려던 시도의 거부만 기록한다",),
        note="",
    ),
    L0Test(
        name="MP-L0-6",
        does="구성 확인: 경우별 계산을 장부와 실측으로 잰다",
        measures="장부 FLOPs, 같은 입력의 wall time 평균과 분위",
        passes="형식 C(구성 확인): 장부의 순서(동화 < 조절 < 형성)는 봉인한 구성(n_f ≥ k_w)에서 "
        "저절로 성립한다. 증명의 근거로 세지 않는다. wall time의 순서는 형식 E",
        p1a_arms=(),
        later_arms="mel-full",
        p1a_condition=False,
        places=(
            *_places(_METRICS, "call.tflop_est", "call.wall_ms"),
            *_places(RECORDS_FILE, "piece.judged"),
        ),
        no_place=("문단별 시간의 구분. 관측에서는 조각이 문단 하나다",),
        note="",
    ),
    L0Test(
        name="MP-L0-7",
        does="형성이나 답 불가로 판정된 입력의 응답 형식을 검사한다",
        measures="세 요소의 존재, evaluator의 보류 정규식 일치",
        passes="형식 C: 100%(틀과 slot으로 만들므로 구성상 성립해야 한다)",
        p1a_arms=("mel-full",),
        later_arms="mel-nostore",
        p1a_condition=True,
        places=(
            *_places(RECORDS_FILE, "piece.judged", "piece.replies", "question.candidates",
                     "question.reply"),
            *_places(PREDICTIONS_FILE, "raw_text", "ask_back_struct"),
            *_places(_CALLS, "text"),
        ),
        no_place=("후보별 추정과 실제 호출 행을 잇는 연결",),
        note="대상은 응답을 내야 하는 입력이다: 새 버퍼를 연 조각과 되묻기로 정해진 질문. 세 요소의 "
        "100%는 그 가운데 가까운 후보가 있고 추정한 글을 값의 칸에 쓸 수 있는 입력에서 센다. 이 둘은 "
        "낸 응답이 아니라 그 앞의 기록(후보, 추정한 글)으로 정한다. 그런 입력이 하나도 없으면 NOT "
        "RUN이다. 후보가 없는 입력(store가 비었을 때)과 추정을 쓰지 못한 입력은 수를 따로 낸다. "
        "되묻기의 꼴과 보류의 정규식은 응답을 내야 하는 모든 입력에서 본다.",
    ),
    L0Test(
        name="MP-L0-8",
        does="Sleep 전후의 state version, 항목의 공고화 표시, Sleep 전 state의 복원",
        measures="계보 필드, 표시, 복원 뒤의 출력",
        passes="형식 C: 계보가 남고 Sleep 전 state를 복원하면 출력이 같다",
        p1a_arms=("hope", "mel-full"),
        later_arms="없음",
        p1a_condition=True,
        places=(
            *_places(RECORDS_FILE, "sleep.sleep_index", "sleep.items"),
            *_places(_EVENTS, "save", "restore"),
            *_places(PREDICTIONS_FILE, "raw_text"),
            *_places(_REASKS, "ask_index", "answer"),
            *_places(_CALLS, "token_ids", "ll_sum"),
        ),
        no_place=("Sleep 전 state의 version",),
        note="",
    ),
    L0Test(
        name="MP-L0-9",
        does="모든 결과의 재현 수준 태그, 원장 합계 대 보고서 합계, 예산 위반 run",
        measures="태그 누락 수, 합계 차이, INVALID 처리",
        passes="형식 C: 누락 0, 차이 0, 위반 run은 INVALID",
        p1a_arms=(),
        later_arms="모든 arm",
        p1a_condition=False,
        places=(
            *_places(_METRICS, "call.tokens_in_logical"),
            *_places(RECORDS_FILE, "arm.manifest"),
            *_places(RESULT_FILE, "invalid_reasons"),
        ),
        no_place=(
            "base와 ctx-full의 재현 수준 태그. 이 둘은 모델 쪽 기록 파일을 쓰지 않는다. 어디에 둘지는 "
            "미정이다",
        ),
        note="",
    ),
)  # fmt: skip


# --- 평문 ---------------------------------------------------------------------------

_ASSUMPTIONS = (
    "schema는 context별 low-rank 변화량이다(D-51의 추천안). store를 보는 MP-L0-2, 3, 4가 여기에 기댄다.",
    "찾지 못했을 때 되묻고, 사용자의 답이나 조각 몇 개가 모이면 새 schema를 만든다(D-57의 추천안 "
    "(a)). MP-L0-7이 여기에 기댄다.",
    "P1을 MVP 구간 P1a와 증명 구간 P1b로 나눈다(D-77의 추천안 (c)). 대상과 통과 조건을 둘로 나눈 것이 "
    "여기에 기댄다.",
)
_DECIDED = (
    "시험마다의 재는 자리와 「자리 없음」",
    "MP-L0-7의 「이 계약의 읽기」. 되묻기의 틀은 가까운 후보가 없으면 추정을 내지 않으므로, 세 요소의 "
    "100%를 어느 입력에서 세는지를 정해야 한다. 문서의 글은 고치지 않았다",
)
_REMARKS = (
    "MP-L0-2의 store.wall_ms는 기록만 하고 판정하지 않는다.",
    "MP-L0-2와 4의 store.content_sha256은 항목이 층을 옮길 때만 적힌다.",
    "MP-L0-6은 P1a에서 장부만 남긴다.",
    f"MP-L0-7의 {_CALLS}의 text는 추정한 글을 본다.",
    "MP-L0-9는 P1a에서 판정하지 않고, 재현 수준 태그와 장부는 네 arm이 모두 남긴다. arm.manifest에 있는 "
    "태그는 hope와 mel-full의 것뿐이다.",
    "MP-L0-9의 call.tokens_in_logical은 합을 보고서의 합계와 견준다.",
    "MP-L0-9의 예산을 넘긴 run: 넘긴 것만으로는 run 폴더의 DONE이 INVALID가 아니다. 채점이 장부에서 "
    f"보고 {RESULT_FILE}의 invalid_reasons에 적는다.",
)
_DIFFERENCES = (
    f"{_D21} 2.2절의 MP-L0-5 행은 판정 기록의 칸을 margin 없이 적고 대기 버퍼를 「대기 context」라고 "
    "부른다. 빠진 칸이 없는지는 fcl/model/contracts/judging.py의 JudgeTrace의 칸 전부로 본다.",
)
_LIMITS = (
    "시험을 돌리는 코드는 여기 없다. 시험마다 그 기제를 만드는 작업이 만든다.",
    f"허용오차의 값은 문서에 아직 없다({_D21} 7.6절의 자리표시). 여기에도 없다.",
    "「자리 없음」의 칸은 그 기제를 만드는 작업이 더한다.",
    f"{RECORDS_FILE}은 시험대의 실행기가 아직 쓰지 않는다. 자리는 칸의 이름이 있다는 뜻이고 값이 적힌다는 "
    "뜻이 아니다.",
    f"{_CALLS}, {_EVENTS}, {RESULT_FILE}의 이름은 코드가 견주지 않는다. 이 목록을 적을 때 시험대의 "
    "코드를 읽어 확인했다.",
)


def _bullets(items: tuple[str, ...]) -> list[str]:
    return [f"   - {item}" for item in items]


def render() -> str:
    """아홉 시험의 평문. 같은 자료면 늘 같은 글이다."""
    lines = [
        "기능 보존 시험(L0)의 목록",
        "",
        f"아홉 모두 아직 돌지 않았다({_NOT_RUN}). 이 목록은 결과가 아니다.",
        f"근거: {_D21} 2.2절의 표 「L0 동작」, 8.3절 표 (나)와 통과 조건. 하는 일, 재는 것, 통과의 글은 "
        "그 표에서 옮겼고, 글 속의 §는 그 문서의 절이다.",
        "",
        "사용자의 확정 전인 가정에 기댄다.",
        *(f"- {item}" for item in _ASSUMPTIONS),
        "",
        "이 계약이 정한 것(문서에 없다).",
        *(f"- {item}" for item in _DECIDED),
        "",
        "자리의 덧붙임",
        *(f"- {item}" for item in _REMARKS),
        "",
        "문서의 차이",
        *(f"- {item}" for item in _DIFFERENCES),
        "",
        "한계",
        *(f"- {item}" for item in _LIMITS),
        "",
        f"재는 자리는 {_METRICS}에서는 행.칸, {RECORDS_FILE}에서는 종류.칸, {_EVENTS}에서는 이벤트의 "
        "이름, 나머지에서는 칸의 이름이다.",
    ]
    for number, test in enumerate(L0_TESTS, 1):
        by_file = itertools.groupby(test.places, key=lambda place: place.file)
        lines += [
            "",
            f"{number}. {test.name}",
            f"   하는 일: {test.does}",
            f"   재는 것: {test.measures}",
            f"   통과: {test.passes}",
            f"   P1a의 대상: {', '.join(test.p1a_arms) or '없음'}",
            f"   P1b에서 더하는 arm: {test.later_arms}",
            f"   P1a의 통과 조건인가: {'예' if test.p1a_condition else '아니다'}",
            "   재는 자리:",
            *_bullets(
                tuple(f"{file}: {', '.join(p._name() for p in group)}" for file, group in by_file)
            ),
            *(["   자리 없음:", *_bullets(test.no_place)] if test.no_place else ["   자리 없음: -"]),
            *([f"   이 계약의 읽기: {test.note}"] if test.note else []),
            f"   상태: {test.status}",
        ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")

"""등록 문서와 docs/21이 여러 칸의 판정의 규칙을 코드와 같게 말하는가."""

from __future__ import annotations

import pytest

from tests.p1.test_overall_common import CRITERIA, PLAN, README

SYNC = "/home/jimmy/repos/full-continual-learning/sources/sync"
SAID = [
    (CRITERIA, "단계 1의 예비 성공의 되풀이가 모두 끝난 뒤에 보고, 그때 단계 1에 확인된 성공이 없으면"),
    (CRITERIA, "시작 조건은 단계 1의 예비 성공의 되풀이가 모두 끝난 뒤에 본다. 그때 단계 1에 확인된 성공(5.3절)"),
    (CRITERIA, "3절의 순서 3, 5, 6(바닥, 분모, 천장)의 조건 가운데 하나 이상이 참이면"),
    (CRITERIA, "단계 2 ~ 4의 칸 26개(OL-1의 칸 포함)는 돌리지 않고 「판정 불가(base·ctx)」로 적는다"),
    (CRITERIA, "셋 가운데 INVALID인 칸이 있으면 그 칸을 다시 돈 뒤에 본다"),
    (CRITERIA, "또는 5.2절의 「base와 ctx만으로 정해지는 판정 불가」라서 돌리지 않았다"),
    (CRITERIA, "보정 단계의 관문에 걸린 기반의 칸과 「판정 불가(base·ctx)」인 칸(5.2절)은 빼고"),
    (
        CRITERIA,
        "셋 모두 예비 반증이면 「예비 반증」이다. 이 규칙은 세 k가 모두 판정된 경우의 것이다. 재지 않은 k가 "
        "남아 있고 예비 성공이 없으면 그 기반의 묶음은 NOT RUN이고, 이미 나온 k의 판정(판정 불가와 INVALID "
        "포함)은 k마다 그대로 함께 적는다. 예비 성공이 하나라도 있으면 재지 않은 k가 있어도 「예비 성공」이다.\n",
    ),
    (CRITERIA, "이름 없는 바닥은 1/n이 아니라 max(acc_base, 1/n)이고 그 파일에 식으로 적는다"),
    (CRITERIA, "다른 기반의 확인된 성공 칸은 「NOT RUN(넘기는 기반이 아님)」이라고 적는다"),
    (CRITERIA, "L1과 L2는 「NOT RUN(그 기반에 넘길 가지 없음)」이고 FAIL이 아니다"),
    (README, "시작 조건은 단계 1의 예비 성공의 되풀이가 모두 끝난 뒤에 본다"),
    (README, "뒤 단계 칸도 돌리지 않고 「판정 불가(base·ctx)」로 적는다"),
    (PLAN, "뒤 단계 칸은 돌리지 않고 「판정 불가(base·ctx)」로 적는다"),
    (PLAN, "「NOT RUN(그 기반에 넘길 가지 없음)」이고 FAIL이 아니며"),
    (PLAN, "다른 기반의 확인된 성공 칸은 「NOT RUN(넘기는 기반이 아님)」이라고 적는다"),
    (PLAN, "이름 없는 바닥 max(acc_base, 1/n), 짝 관계"),
    (PLAN, f"이 원문을 옮긴 블록은 [2026-12-08-discussion.md]({SYNC}/2026-12-08-discussion.md)에 있다"),
    (PLAN, f"사용자의 말의 원문은 [2026-12-23-discussion.md]({SYNC}/2026-12-23-discussion.md)에 있다"),
]


@pytest.mark.parametrize(("text", "phrase"), SAID, ids=range(len(SAID)))
def test_the_documents_say_the_rule_once(text, phrase):
    assert text.count(phrase) == 1


def test_the_replaced_sentences_are_gone():
    assert "이름 없는 바닥 1/n" not in CRITERIA + PLAN
    assert "dev 되풀이는 확인된 성공 칸에만" not in CRITERIA
    lines = PLAN.splitlines()
    assert not [line for line in lines if "sources/sync에" in line and "아직 없다" in line]

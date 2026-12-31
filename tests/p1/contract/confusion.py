"""혼동 금지 항목의 이름을 시험 함수에 다는 표시.

항목마다 거부하는 시험이 있는지는 시험 파일의 글을 ast로 읽어 센다. 그래서 인자는 문자열
상수로만 준다. 표시가 붙은 시험은 그 항목의 섞은 입력을 실제로 넣고 거부를 본다.
"""

from __future__ import annotations


def confusion(name: str):
    """시험 함수에 항목의 이름을 달고 그 함수를 그대로 돌려준다. 여럿 붙일 수 있다."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("a confusion mark needs the name of the item")

    def mark(test):
        test.confusions = (name, *getattr(test, "confusions", ()))
        return test

    return mark

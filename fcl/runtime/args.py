"""fcl/runtime/의 명령이 함께 쓰는 인자 parser.

argparse는 기본으로 줄여 쓴 인자(`--vol in`)를 알아서 풀고, 값 하나짜리 인자를 두 번 주면 말없이
뒤의 값을 쓴다. 그러면 명령줄을 읽어 만든 실행 기록이 실제 실행과 달라진다. `StrictParser`는 둘을
오류(종료 코드 2)로 끝낸다. 기록 쪽의 같은 규칙은 `fcl.runtime.manifest.select_flags`에 있다.

여러 번 주는 인자는 `append`, `extend`, `count`로 선언한다. 그 밖의 인자는 값이 없는 것(`store_true`)도
한 번만 받는다. 부분 명령의 parser와 `parents`로 물려받은 인자에도 같은 규칙이 걸린다.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

_REPEATABLE = (argparse._AppendAction, argparse._AppendConstAction, argparse._CountAction)


class StrictParser(argparse.ArgumentParser):
    """줄여 쓴 인자와, 여러 번 주도록 선언하지 않은 인자의 되풀이를 거부한다."""

    def __init__(self, *args, **kwargs) -> None:
        # `add_subparsers`는 이 클래스로 부분 명령의 parser를 만든다. 줄임 금지는 이어지지 않으므로
        # 만들 때마다 건다.
        super().__init__(*args, **{**kwargs, "allow_abbrev": False})
        self._given: set[argparse.Action] = set()

    def parse_known_args(self, args=None, namespace=None):
        self._given = set()
        return super().parse_known_args(args, namespace)

    def _get_values(self, action, arg_strings):
        # 인자 하나를 읽을 때마다 한 번 불린다. argparse에 공개된 자리가 없어 이것을 쓴다(Python은
        # 3.12로 고정돼 있고, 자리가 바뀌면 되풀이의 시험이 실패한다).
        if action.option_strings and not isinstance(action, _REPEATABLE):
            if action in self._given:
                raise argparse.ArgumentError(action, "given more than once")
            self._given.add(action)
        return super()._get_values(action, arg_strings)


def command_words(parser: argparse.ArgumentParser, words: Sequence[str]) -> list[str]:
    """`argparse.REMAINDER`로 받은 낱말에서 앞의 `--`를 뗀 명령. 명령의 인자는 손대지 않는다.

    argparse는 빈칸이 든 모르는 인자(`--expec=a b`)를 위치 인자로 읽는다. `--` 없이 `-`로 시작하는
    낱말은 명령이 아니라 잘못 쓴 인자로 보고 거부한다.
    """
    if words[:1] == ["--"]:
        return list(words[1:])
    if words and words[0].startswith("-"):
        parser.error(f"unrecognized arguments: {words[0]}")
    return list(words)

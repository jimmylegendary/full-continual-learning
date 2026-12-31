"""빈 자리다. 쓰지도 배우지도 답하지도 않는다. Melete 군의 어댑터가 들어올 곳이다.

쓰기 규칙(docs/21-p1-melete-mvp.md 9.1절의 P1-T08), 바깥 loop의 학습(P1-T09), schema store(P1-T19),
판정과 되묻기(P1-T20)가 이것을 진짜 어댑터로 바꾼다. 하는 일과 하지 않는 일은 `placeholder` 모듈에 있다.
"""

from __future__ import annotations

from fcl.model.groups.placeholder import PlaceholderAdapter


class MeleteAdapter(PlaceholderAdapter):
    GROUP = "melete"
    ARM = "mel-full"

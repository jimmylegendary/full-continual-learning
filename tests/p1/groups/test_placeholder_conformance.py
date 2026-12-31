"""Melete 군의 빈 자리가 시험대의 어댑터 계약 시험을 지나는가.

실제 runtime과 실제 backend, 무작위 초기화 소형 모델(CPU)로 돈다. 보이는 것은 계약을 지키는 동작뿐이다:
빈 자리는 쓰지도 배우지도 답하지도 않는다. mel-full은 시험하는 동안 등록표에서 연다.

모델 호출의 항목은 빈 자리에 해당하지 않아 「모델을 한 번도 부르지 않는다」로 바꾸었다. 어댑터가 모델을
부르게 되면 원래 항목의 실패를 보는 시험이 실패한다: 그때 바꾼 항목을 지우고 원래 것으로 되돌린다.
"""

from __future__ import annotations

import pytest

from fcl.contracts import registry
from fcl.model.groups.melete import MeleteAdapter
from tests.contract.conformance import (
    AdapterConformance,
    Harness,
    Subject,
    ask_all,
    assert_ended_ok,
    pieces,
)
from tests.contract.test_adapter_conformance import TINY, tiny_dir  # noqa: F401
from tests.p0.runtime_doubles import calls, lines, metrics


class PlaceholderConformance(AdapterConformance):
    """계약 시험 열 가운데 하나를 바꾸고, 그 원래 항목이 실패하는 까닭을 보는 시험을 더한다."""

    def test_every_model_call_is_metered(self, subject, tmp_path):
        """바꾼 항목: 돈 forward, 장부의 호출 행, 원시 호출 줄이 모두 0이고 run은 OK로 닫힌다."""
        harness = Harness(subject, tmp_path)
        with harness.session() as client:
            client.ok("experience_add", pieces(1, 2))
            client.ok("end_feed")
            ask_all(client, subject.modes, "a")
            client.ok("shutdown")
        assert harness.forwards == []
        assert calls(metrics(tmp_path)) == []
        assert lines(tmp_path / "runs/r1/outputs/calls.jsonl") == []
        assert_ended_ok(tmp_path)

    def test_the_original_model_call_item_fails_for_no_call(self, subject, tmp_path):
        with pytest.raises(AssertionError, match="did not call the model at all"):
            super().test_every_model_call_is_metered(subject, tmp_path)


class TestMeletePlaceholder(PlaceholderConformance):
    @pytest.fixture
    def subject(self, tiny_dir, monkeypatch):  # noqa: F811
        monkeypatch.setitem(registry.ARMS["melete"], "mel-full", None)
        return Subject(MeleteAdapter, "mel-full", str(tiny_dir), TINY, group="melete")

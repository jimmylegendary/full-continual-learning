"""hope-nosleep의 계약을 무작위 초기화 소형 CPU 모델로 검사한다."""

import pytest

from fcl.contracts import registry
from fcl.model.groups.hope import HopeAdapter
from tests.contract.conformance import AdapterConformance, Subject
from tests.contract.test_adapter_conformance import TINY, tiny_dir  # noqa: F401


class TestHopeNoSleepConformance(AdapterConformance):
    @pytest.fixture
    def subject(self, tiny_dir, monkeypatch):  # noqa: F811
        monkeypatch.setitem(registry.ARMS["hope"], "hope-nosleep", None)
        return Subject(HopeAdapter, "hope-nosleep", str(tiny_dir), TINY, group="hope")

"""transformer 군의 두 arm이 계약 시험 묶음(`conformance.py`)을 지나는가.

**초안. 실제 가중치 통과는 NOT RUN, 확정은 P0-2.** 무작위 초기화 소형 모델(CPU)과 실제 backend,
실제 runtime으로 돈다. 일부러 state를 바꾸는 어댑터를 이 묶음이 잡는 것도 본다(그 어댑터는 시험용이고
통과를 말하는 데 쓰지 않는다).
"""

from __future__ import annotations

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts.errors import STATE_MUTATED
from tests.contract.conformance import AdapterConformance, Subject
from tests.p0 import tiny_model

TINY = "local:fcl-tests/random-init-tiny"


@pytest.fixture(scope="module")
def tiny_dir(tmp_path_factory):
    """무작위 초기화 소형 모델 폴더."""
    root = tmp_path_factory.mktemp("conformance-model")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    return tiny_model.build_tiny_model(root / "tokenizer", root / "model", 0)


def subject_of(tiny_dir, arm: str, make_adapter=TransformerAdapter) -> Subject:
    return Subject(make_adapter, arm=arm, model_dir=str(tiny_dir), base=TINY)


class TestBaseConformance(AdapterConformance):
    @pytest.fixture
    def subject(self, tiny_dir):
        return subject_of(tiny_dir, "base")


class TestCtxFullConformance(AdapterConformance):
    @pytest.fixture
    def subject(self, tiny_dir):
        return subject_of(tiny_dir, "ctx-full")


class ForgettingWhileAnswering(TransformerAdapter):
    """답하면서 state를 바꾼다(가장 오래된 조각을 버린다)."""

    def ask(self, question, mode):
        answer = super().ask(question, mode)
        self._pieces = self._pieces[1:]
        return answer


class ForgettingWhileSaving(TransformerAdapter):
    def save(self, directory):
        super().save(directory)
        self._pieces = self._pieces[1:]


@pytest.mark.parametrize(
    ("make_adapter", "check"),
    [
        (ForgettingWhileAnswering, "test_a_question_keeps_the_state"),
        (ForgettingWhileSaving, "test_save_and_restore_give_the_same_state_and_answers"),
    ],
)
def test_the_suite_catches_an_adapter_that_changes_its_state(
    tiny_dir, tmp_path, make_adapter, check
):
    subject = subject_of(tiny_dir, "ctx-full", make_adapter)
    with pytest.raises(AssertionError, match=STATE_MUTATED):
        getattr(AdapterConformance(), check)(subject, tmp_path)

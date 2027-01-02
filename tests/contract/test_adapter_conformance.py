"""transformer 군의 두 arm이 계약 시험 묶음(`conformance.py`)을 지나는가.

**초안. 실제 가중치 통과는 NOT RUN, 확정은 P0-2.** 무작위 초기화 소형 모델(CPU)과 실제 backend,
실제 runtime으로 돈다. 투입하면서 학습하고 sleep과 store가 있는 시험의 군(`path_group.py`)도 같은 묶음을
지난다. 일부러 state를 바꾸는 어댑터를 이 묶음이 잡는 것도 본다(그 어댑터는 시험용이고
통과를 말하는 데 쓰지 않는다).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.arms.manifest import arm_settings
from fcl.contracts.adapter import Capabilities, GroupAdapter
from fcl.contracts.errors import ContractError, STATE_MUTATED, UNSUPPORTED_OP
from fcl.contracts.files import Question
from tests.contract.conformance import AdapterConformance, Subject
from tests.p0 import tiny_model
from tests.p0.path_group import PathGroup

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


class TestNp0Conformance(AdapterConformance):
    @pytest.fixture
    def subject(self, tiny_dir):
        return Subject(
            TransformerAdapter, arm="np0", model_dir=str(tiny_dir), base=TINY,
            modes=("gen", "choice-gen"),
        )


class TestPathGroupConformance(AdapterConformance):
    @pytest.fixture
    def subject(self, tiny_dir):
        return subject_of(tiny_dir, "ctx-full", PathGroup)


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


class ForgettingWhileDiffing(TransformerAdapter):
    def diff(self):
        self._pieces = self._pieces[1:]
        return super().diff()


@pytest.mark.parametrize(
    ("make_adapter", "check"),
    [
        (ForgettingWhileAnswering, "test_a_question_keeps_the_state"),
        (ForgettingWhileSaving, "test_save_and_restore_give_the_same_state_and_answers"),
        (ForgettingWhileDiffing, "test_the_reads_of_a_declared_capability_are_answered"),
    ],
)
def test_the_suite_catches_an_adapter_that_changes_its_state(
    tiny_dir, tmp_path, make_adapter, check
):
    subject = subject_of(tiny_dir, "ctx-full", make_adapter)
    with pytest.raises(AssertionError, match=STATE_MUTATED):
        getattr(AdapterConformance(), check)(subject, tmp_path)


class ReopenOnly(TransformerAdapter):
    """조회의 능력을 하나도 표시하지 않은 군. `diff`는 계약의 기본(거부)이다."""

    def capabilities(self):
        return Capabilities(reopen_feed=True)

    def diff(self):
        return GroupAdapter.diff(self)


class NoCallBackend:
    """Backend stub that records any operation the unsupported readout might attempt."""

    def __init__(self, chat_template_sha256=None):
        self.model_record = {"chat_template_sha256": chat_template_sha256}
        self.calls = 0

    def count_tokens(self, prompt):
        self.calls += 1
        raise AssertionError("unsupported mode reached the backend")

    def generate(self, prompt, **kwargs):
        self.calls += 1
        raise AssertionError("unsupported mode reached the backend")

    def loglik(self, context, continuations):
        self.calls += 1
        raise AssertionError("unsupported mode reached the backend")


@pytest.mark.parametrize("chat_template_sha256", [None, "a" * 64])
def test_np0_settings_are_deterministic_and_follow_the_backend_template(chat_template_sha256):
    backend = NoCallBackend(chat_template_sha256)
    adapter = TransformerAdapter()
    adapter.open_session(
        SimpleNamespace(arm="np0", checkpoint=None, diagnostic_input=None), backend, None,
    )

    expected = arm_settings("np0", chat_template_sha256 is not None)
    assert adapter.arm_manifest() == expected == arm_settings(
        "np0", chat_template_sha256 is not None,
    )
    assert adapter._np0._chat_template is (chat_template_sha256 is not None)
    assert expected["readout_modes"] == ("gen", "choice-gen")


def test_np0_choice_pmi_is_refused_before_the_backend():
    backend = NoCallBackend()
    adapter = TransformerAdapter()
    adapter.open_session(
        SimpleNamespace(arm="np0", checkpoint=None, diagnostic_input=None), backend, None,
    )

    with pytest.raises(ContractError) as caught:
        adapter.ask(Question("i1", "What happened?"), "choice-pmi")
    assert caught.value.code == UNSUPPORTED_OP
    assert backend.calls == 0


@pytest.mark.parametrize("check", [
    "test_the_reads_of_a_declared_capability_are_answered",
    "test_ops_without_a_capability_are_refused",
])  # fmt: skip
def test_a_group_that_declares_no_read_passes_as_it_is(tiny_dir, tmp_path, check):
    getattr(AdapterConformance(), check)(subject_of(tiny_dir, "base", ReopenOnly), tmp_path)

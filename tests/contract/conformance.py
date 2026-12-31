"""군 어댑터의 계약 시험 묶음(docs/22 C5, docs/18 §10.1).

**초안. 실제 가중치 통과는 NOT RUN, 확정은 P0-2.**

어댑터를 만드는 함수 하나를 받아 실제 runtime(`serve`)과 실제 backend(`open_backend`)로 돌린다.
어댑터 말고는 대역이 없다. 무작위 초기화 소형 모델을 주면 보이는 것은 계약을 지키는 동작뿐이고
답의 품질은 아니다.

쓰는 법: 시험 모듈에서 `AdapterConformance`를 상속한 class(이름은 `Test`로 시작)를 만들고 `subject`
fixture로 `Subject`를 준다. 군의 이름과 arm은 등록표(`registry`)에 있어야 한다: runtime이 먼저
확인한다.

    class TestMine(AdapterConformance):
        @pytest.fixture
        def subject(self, model_dir):
            return Subject(MyAdapter, arm="ctx-full", model_dir=str(model_dir), base="local:…")

보는 것: 투입 전 질문 거부, 질문의 state 불변, 저장·복원 동등, 철회와 교체의 동등, 모든 모델 호출이
계량기에 남음, 정답 경로 없음, 능력이 없는 op 거부, 능력을 표시한 조회의 성공, 칸을
잇는 다시 투입, arm 설정의 봉인.

보지 않는 것: 답의 품질, 실제 가중치, 장치 사이의 결정성, 만든 글의 origin 표시(어댑터의 state를
읽을 일반적인 길이 없어 arm마다의 시험이 본다).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from fcl.contracts.adapter import GroupAdapter, arm_manifest_sha256
from fcl.contracts.canon import root_id
from fcl.contracts.errors import FEED_NOT_CLOSED, UNSUPPORTED_OP
from fcl.contracts.vocab import HOLD_ANSWER, READOUT_MODES
from fcl.runtime.backend.loader import open_backend
from fcl.runtime.config import RunConfig
from fcl.runtime.manifest import read_manifest
from tests.p0.runtime_doubles import (
    done,
    events,
    lines,
    metrics,
    piece,
    running,
    start_payload,
    world_config,
)

OPTIONS = ["glowed", "froze", "sank", "rang", HOLD_ANSWER]
QUESTION = "What did Kade the keeper do at the mill?"
_MADE: type[GroupAdapter] | None = None  # 이 시험이 지금 만드는 어댑터의 등록표 항목


@dataclass(frozen=True)
class Subject:
    """검사할 것. `make_adapter`는 인자 없이 새 어댑터를 준다."""

    make_adapter: Callable[[], GroupAdapter]
    arm: str
    model_dir: str
    base: str
    group: str = "transformer"
    served_w: int = 2048
    modes: tuple[str, ...] = READOUT_MODES


def _register(make_adapter: Callable[[], GroupAdapter]) -> str:
    """등록표의 항목이 되는 class 하나. 만들면 `make_adapter()`의 것이 나온다."""
    global _MADE

    class Made(GroupAdapter):
        def __new__(cls):
            return make_adapter()

    _MADE = Made
    return f"{__name__}:_MADE"


class Harness:
    """폴더 `root` 아래에서 runtime 하나를 돈다. `forwards`는 모델이 실제로 돈 forward(층 0)의 수,
    `adapters`는 만든 어댑터, `specs`는 어댑터가 받은 session_start의 것이다."""

    def __init__(self, subject: Subject, root: Path, config: RunConfig | None = None):
        self.subject, self.root = subject, root
        self.config = config or RunConfig(model_dir=subject.model_dir)
        self.forwards: list[int] = []
        self.adapters: list[GroupAdapter] = []
        self.specs: list = []

    def _open(self, *args, **kwargs):
        backend = open_backend(*args, **kwargs)
        backend._model.model.layers[0].register_forward_hook(lambda *_: self.forwards.append(1))
        return backend

    def _make(self) -> GroupAdapter:
        adapter = self.subject.make_adapter()
        opened = adapter.open_session

        def open_session(spec, backend, meter):
            self.specs.append(spec)
            opened(spec, backend, meter)

        adapter.open_session = open_session
        self.adapters.append(adapter)
        return adapter

    def payload(self, run_id: str = "r1") -> dict:
        subject = self.subject
        seeds = {"world_seed": 1 if self.config.world else None}
        return start_payload(
            self.root, run_id=run_id, group=subject.group, arm=subject.arm, base=subject.base,
            served_w=subject.served_w, seeds=seeds,
        )  # fmt: skip

    @contextmanager
    def session(self):
        """session_start까지 마친 `Client`. `client.started`가 그 응답이다."""
        groups = {self.subject.group: _register(self._make)}
        with running(config=self.config, groups=groups, open_backend=self._open) as client:
            client.started = client.ok("session_start", self.payload())
            yield client


def ask(client, item_id: str, mode: str, text: str = QUESTION) -> dict:
    options = {} if mode == "gen" else {"options": OPTIONS}
    return client.ok("ask", {"item_id": item_id, "question": text, "mode": mode, **options})


def answer_of(response: dict) -> tuple:
    """두 답이 같은지 견줄 것."""
    scores = response.get("logprobs_by_option")
    return (
        response["raw_text"], response["retry_texts"], response["response_kind"],
        None if scores is None else [(s["ll_cond_sum"], s["ll_prior_sum"]) for s in scores],
    )  # fmt: skip


def ask_all(client, modes, prefix: str) -> list[tuple]:
    return [answer_of(ask(client, f"{prefix}-{mode}", mode)) for mode in modes]


def assert_ended_ok(root: Path) -> None:
    end = done(root)
    assert end["status"] == "OK", end


def pieces(*numbers: int, reopen: bool = False) -> dict:
    extra = {"reopen": True} if reopen else {}
    return {"pieces": [piece(number) for number in numbers], **extra}


class AdapterConformance:
    """상속한 class에서 `subject` fixture를 준다(모듈 설명)."""

    def test_a_question_before_the_feed_ends_is_refused(self, subject, tmp_path):
        with Harness(subject, tmp_path).session() as client:
            payload = {"item_id": "i1", "question": QUESTION, "mode": "gen"}
            assert client.refused("ask", payload) == FEED_NOT_CLOSED
            client.ok("experience_add", pieces(1))
            assert client.refused("ask", payload) == FEED_NOT_CLOSED
            client.ok("end_feed")
            client.ok("ask", payload)
            client.ok("shutdown")
        assert_ended_ok(tmp_path)

    def test_a_question_keeps_the_state(self, subject, tmp_path):
        with Harness(subject, tmp_path).session() as client:
            client.ok("experience_add", pieces(1, 2))
            client.ok("end_feed")
            for mode in subject.modes:
                before = client.digest()
                first = answer_of(ask(client, f"a-{mode}", mode))
                assert client.digest() == before, f"the state changed while answering ({mode})"
                assert answer_of(ask(client, f"a-{mode}", mode)) == first
            client.ok("shutdown")
        assert_ended_ok(tmp_path)

    def test_save_and_restore_give_the_same_state_and_answers(self, subject, tmp_path):
        with Harness(subject, tmp_path).session() as client:
            client.ok("experience_add", pieces(1, 2))
            client.ok("end_feed")
            answers = ask_all(client, subject.modes, "a")
            saved = client.ok("save", {"snapshot": "kept"})["state_digest"]
            client.ok("experience_add", pieces(3, reopen=True))
            client.ok("end_feed")
            assert client.digest() != saved
            restored = client.ok("restore", {"snapshot": "kept", "reopen": True})
            assert restored["state_digest"] == saved
            # 투입을 끝낸 저장본이라 넣은 것 없이 받은 end_feed는 state를 바꾸지 않는다
            assert client.ok("end_feed")["state_digest"] == saved
            assert ask_all(client, subject.modes, "a") == answers
            client.ok("shutdown")
        assert_ended_ok(tmp_path)

    def test_retracting_equals_never_feeding_the_piece(self, subject, tmp_path):
        with Harness(subject, tmp_path / "retract").session() as client:
            client.ok("experience_add", pieces(1, 2, 3))
            client.ok("end_feed")
            client.ok("source_retract", {"root_id": root_id("p2", "Piece 2."), "reopen": True})
            client.ok("end_feed")
            after = (client.digest(), ask_all(client, subject.modes, "a"))
            client.ok("shutdown")
        with Harness(subject, tmp_path / "never").session() as client:
            client.ok("experience_add", pieces(1, 3))
            client.ok("end_feed")
            fresh = (client.digest(), ask_all(client, subject.modes, "a"))
            client.ok("shutdown")
        assert after == fresh
        assert_ended_ok(tmp_path / "retract")
        assert_ended_ok(tmp_path / "never")

    def test_replacing_equals_feeding_the_new_text(self, subject, tmp_path):
        new = "Kade is no longer the keeper."
        with Harness(subject, tmp_path / "replace").session() as client:
            client.ok("experience_add", pieces(1, 2, 3))
            client.ok("end_feed")
            payload = {"root_id": root_id("p2", "Piece 2."), "text": new, "reopen": True}
            client.ok("source_replace", payload)
            client.ok("end_feed")
            after = (client.digest(), ask_all(client, subject.modes, "a"))
            client.ok("shutdown")
        with Harness(subject, tmp_path / "never").session() as client:
            client.ok("experience_add", {"pieces": [piece(1), piece(2, new), piece(3)]})
            client.ok("end_feed")
            fresh = (client.digest(), ask_all(client, subject.modes, "a"))
            client.ok("shutdown")
        assert after == fresh
        assert_ended_ok(tmp_path / "replace")
        assert_ended_ok(tmp_path / "never")

    def test_every_model_call_is_metered(self, subject, tmp_path):
        harness = Harness(subject, tmp_path)
        with harness.session() as client:
            client.ok("experience_add", pieces(1, 2))
            client.ok("end_feed")
            ask_all(client, subject.modes, "a")
            client.ok("shutdown")
        rows = [row for row in metrics(tmp_path) if row["row_type"] == "call"]
        raw = lines(tmp_path / "runs/r1/outputs/calls.jsonl")
        assert harness.forwards, "the adapter did not call the model at all"
        assert sum(row["n_forward"] for row in rows) == len(harness.forwards)
        assert [line["call_index"] for line in raw] == [row["call_index"] for row in rows]
        assert_ended_ok(tmp_path)

    def test_no_path_to_the_answers_is_given(self, subject, tmp_path):
        oracle = tmp_path / "oracle"
        oracle.mkdir()
        (oracle / "items.jsonl").write_text('{"gold": "GOLD-SENTINEL"}\n')
        harness = Harness(subject, tmp_path)
        with harness.session() as client:
            client.ok("experience_add", pieces(1))
            client.ok("end_feed")
            ask_all(client, subject.modes, "a")
            client.ok("save", {})
            client.ok("shutdown")
        (spec,) = harness.specs
        assert not any("oracle" in str(value) for value in vars(spec).values())
        assert events(tmp_path, "oracle-blocked") == []
        assert_ended_ok(tmp_path)

    def test_ops_without_a_capability_are_refused(self, subject, tmp_path):
        with Harness(subject, tmp_path).session() as client:
            client.ok("experience_add", pieces(1))
            client.ok("end_feed")
            capabilities = client.started["capabilities"]
            before = client.digest()
            payload = {"questions": [{"item_id": "i1", "question": QUESTION}], "mode": "gen"}
            for op, body, name in (
                ("fork_probe", payload, "fork_probe"), ("sleep", {}, "sleep"),
                ("store", {"action": "ls"}, "store"), ("diff", {}, "diff"),
            ):  # fmt: skip
                if name not in capabilities:
                    assert client.refused(op, body) == UNSUPPORTED_OP, op
            assert client.digest() == before
            ask(client, "a", "gen")  # 물은 문항이 없는 run은 끝난 run이 아니다
            client.ok("shutdown")
        assert_ended_ok(tmp_path)

    def test_the_reads_of_a_declared_capability_are_answered(self, subject, tmp_path):
        """표시한 능력만 부른다. 표시하지 않은 것의 거부는 위의 시험이 본다."""
        with Harness(subject, tmp_path).session() as client:
            capabilities = client.started["capabilities"]
            probe = {"questions": [{"item_id": "i1", "question": QUESTION}], "mode": "gen"}
            reads = [(op, body) for op, body in (
                ("diff", {}), ("store", {"action": "ls"}), ("fork_probe", probe),
            ) if op in capabilities]  # fmt: skip
            client.ok("experience_add", pieces(1, 2))
            for state in ("feed_open", "feed_closed"):
                assert client.ok("status")["state"] == state
                before = client.digest()
                for op, body in reads:
                    client.ok(op, body)
                    assert client.digest() == before, f"{op} changed the state ({state})"
                if state == "feed_open":
                    client.ok("end_feed")
            ask(client, "a", "gen")  # 물은 문항이 없는 run은 끝난 run이 아니다
            client.ok("shutdown")
        assert_ended_ok(tmp_path)

    def test_tiers_are_fed_one_after_another(self, subject, tmp_path):
        """칸 셋: 조각 하나, 둘, 그리고 새 조각이 없는 둘."""
        config = world_config(1, 2, 2, model_dir=subject.model_dir)
        with Harness(subject, tmp_path, config).session() as client:
            assert "reopen_feed" in client.started["capabilities"]
            client.ok("experience_add", pieces(1))
            client.ok("end_feed")
            ask(client, "a", "gen")
            client.ok("experience_add", pieces(2, reopen=True))
            client.ok("end_feed")
            ask(client, "a", "gen")
            before = client.digest()
            assert client.ok("end_feed", {"reopen": True})["state_digest"] == before
            ask(client, "a", "gen")
            client.ok("shutdown")
        assert_ended_ok(tmp_path)

    def test_the_arm_manifest_is_sealed(self, subject, tmp_path):
        harness = Harness(subject, tmp_path)
        with harness.session() as client:
            client.ok("experience_add", pieces(1))
            client.ok("end_feed")
            ask(client, "a", "gen")
            (adapter,) = harness.adapters
            settings = adapter.arm_manifest()
            client.ok("shutdown")
        digest = arm_manifest_sha256(settings)
        assert client.started["arm_manifest_sha256"] == digest
        manifest = read_manifest(tmp_path / "runs/r1")
        assert manifest["execution"]["arm_manifest_sha256"] == digest
        assert_ended_ok(tmp_path)

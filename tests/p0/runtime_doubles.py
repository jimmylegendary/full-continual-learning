"""runtime 시험의 대역: 계약을 지키는 시험용 어댑터(AdapterDouble)와 backend(BackendDouble).

모델이 없다. 이 대역으로 통과한 시험은 통신, 세션, 장부, 기록의 동작만 보인다. 「arm이 돈다」는
증거가 아니다.

`running`은 `serve`를 thread에서 돌려 요청을 하나씩 주고받게 한다. 자식 프로세스로 도는 시험은
이 모듈을 띄운다. 끝날 때 표준 오류의 마지막 줄에 올라와 있는 `fcl.bench`, `fcl.model`의 모듈을
적는다.

    python -m tests.p0.runtime_doubles [--config <파일>] [--adapter <이름>] [--die <자리>]
"""

from __future__ import annotations

import argparse
import copy
import errno
import importlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager, suppress
from dataclasses import replace
from pathlib import Path

import fcl
from fcl.contracts.adapter import (
    Answer,
    BackendSpec,
    Capabilities,
    GeneratedText,
    Generation,
    GroupAdapter,
    Score,
    SourcePiece,
    StateChange,
    StateSize,
    digest_state,
)
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import BAD_REQUEST, ContractError
from fcl.contracts.ledger import parse_metrics
from fcl.contracts.protocol import SEEDS, Request, Response, decode_line, encode_line
from fcl.contracts.vocab import BUDGET_KEYS, STORE_LAYERS, TIERS
from fcl.runtime import manifest as records
from fcl.runtime.config import RunConfig, read_config
from fcl.runtime.manifest import read_done
from fcl.runtime.recorder import append_run_line
from fcl.runtime.server import claim_stdout, serve

HASH = "a" * 64
MODEL = "fcl-tests/double"
REVISION = "d" * 40
CODE = {"commit": "c" * 40, "dirty": False, "diff_sha256": None, "source": "test"}
UTC = "2026-12-23T01:00:00Z"
TOKENS_OUT = 3  # BackendDouble의 생성 한 번이 내는 token 수
REPLY = "glowed"


# --- backend ----------------------------------------------------------------------------


class BackendDouble:
    """정해진 글과 점수를 낸다. 부르는 차례는 실제 backend와 같다: before_op → 연산 → 계량 →
    raw_sink.

    계량이 예외를 내도 raw_sink를 부른 뒤에 올린다. `forwards`는 실제로 한 연산의 수다(거부된 것은
    들지 않는다). 입력 token 수는 빈칸으로 나눈 낱말의 수다.
    """

    def __init__(self, spec: BackendSpec, meter, raw_sink=None, before_op=None, *, record=None):
        self.spec = spec
        self.abilities = ("generate", "loglik")
        self.model_record = {
            "id": spec.model_id,
            "revision": spec.revision,
            "files": {"model.safetensors": HASH},
            "tokenizer_sha256": HASH,
            "chat_template_sha256": None,
            **(record or {}),
        }
        self.model_max_context = 4096
        self.weights_origin = "pinned-revision"
        self.kv_cache_tokens = 0
        self.block_open = False  # 군이 autograd 블록을 연 채 두었다고 시험이 표시한다
        self.forwards = 0
        self.weights = HASH
        self._token_counts = None
        self._meter = meter
        self._raw_sink = raw_sink
        self._before_op = before_op

    @property
    def stop_token_ids(self):
        return (TOKENS_OUT - 1,)  # 생성이 내는 마지막 token

    def weights_sha256(self):
        return self.weights

    def encode(self, text, *, template):
        return tuple(range(len(text.split())))  # 이 대역에는 template이 없다

    def _report(self, call_kind, prompt, raw, **amounts):
        if self._before_op is not None:
            self._before_op()
        self.forwards += 1
        digest = sha256_hex(prompt.encode())  # template이 없어 넣은 글도 같다
        record = {
            "call_kind": call_kind, "prompt_sha256": digest, "input_sha256": digest, **raw
        }  # fmt: skip
        try:
            self._meter.call(call_kind, wall_ms=1.0, tflop_est=0.5, **amounts)
        except Exception:
            if self._raw_sink is not None:
                with suppress(Exception):
                    self._raw_sink(record)
            raise
        if self._raw_sink is not None:
            self._raw_sink(record)

    def count_tokens(self, prompt):
        count = len(prompt.split())
        if self._token_counts is not None:
            self._token_counts[sha256_hex(prompt.encode())] = count
        return count

    @contextmanager
    def counted_tokens(self):
        counts = {}
        self._token_counts = counts
        try:
            yield counts.get
        finally:
            self._token_counts = None

    def generate(self, prompt, *, max_new_tokens, retry_index=0):
        tokens_in = self.count_tokens(prompt)
        self._report(
            "generate",
            prompt,
            {"text": REPLY},
            tokens_in_logical=tokens_in,
            tokens_out=TOKENS_OUT,
            retry_index=retry_index,
        )
        return Generation(REPLY, tuple(range(TOKENS_OUT)), tokens_in)

    def loglik(self, context, continuations):
        scores = []
        for text in continuations:
            tokens_in = self.count_tokens(f"{context} {text}")
            self._report(
                "loglik", context, {"ll_sum": -1.5}, tokens_in_logical=tokens_in, tokens_out=0
            )
            scores.append(Score(-1.5, len(text.split())))
        return tuple(scores)

    def _absent(self, *args, **kwargs):
        raise NotImplementedError

    activations = autograd = attach_delta = replace_delta = detach_delta = _absent

    def watch_blocks(self):
        def close_open_block():
            was_open, self.block_open = self.block_open, False
            return was_open

        return close_open_block

    def drop_kv_cache(self):
        pass


class OpenBackendDouble:
    """`loader.open_backend` 자리의 대역. `changes`의 값은 청한 것과 다르게 연다."""

    def __init__(self, *, weights_origin="pinned-revision", record=None, weights=HASH, **changes):
        self.backends: list[BackendDouble] = []
        self._weights = weights
        self._changes = changes
        self._weights_origin = weights_origin
        self._record = record

    def __call__(self, spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        spec = replace(spec, revision=spec.revision or REVISION)
        backend = BackendDouble(
            replace(spec, **self._changes), meter, raw_sink, before_op, record=self._record
        )
        backend.weights_origin, backend.weights = self._weights_origin, self._weights
        self.backends.append(backend)
        return backend


# --- 어댑터 -------------------------------------------------------------------------------


class AdapterDouble(GroupAdapter):
    """조각을 목록으로 갖고 질문마다 모델을 한 번 부른다. 질문에 `twice`가 있으면 두 번이다."""

    def open_session(self, spec, backend, meter):
        self.spec, self.backend, self.meter = spec, backend, meter
        self.pieces = []

    def capabilities(self):
        return Capabilities(reopen_feed=True)

    def arm_manifest(self):
        return {"name": "double", "max_new_tokens": 40}

    def _change(self):
        # GeneratedText도 글이 있으므로 크기에 든다
        size = sum(len(part.text.encode()) for part in self.pieces)
        return StateChange(StateSize(state_bytes=size, records=len(self.pieces)))

    def feed_piece(self, piece):
        self.pieces.append(piece)
        return self._change()

    def end_feed(self):
        return self._change()

    def ask(self, question, mode):
        if mode == "choice-pmi":
            scores = self.backend.loglik(question.question, question.options)
            return Answer("", None, "hold", logprobs_by_option=[
                {"option_index": index, "ll_cond_sum": score.ll_sum, "ll_prior_sum": -2.0,
                 "n_tokens": score.n_tokens}
                for index, score in enumerate(scores)
            ])  # fmt: skip
        text = self.backend.generate(question.question, max_new_tokens=40).text
        if "twice" not in question.question:
            return Answer(text, text, "answer")
        again = self.backend.generate(question.question, max_new_tokens=40, retry_index=1).text
        return Answer("", again, "answer", retry_texts=(again,))

    def state_digest(self):
        return digest_state({"pieces": self.pieces})

    def fork_probe(self, questions, mode):
        return super().fork_probe(questions, mode)

    def diff(self):
        return super().diff()

    def sleep(self):
        return super().sleep()

    def save(self, directory):
        with open(directory / "parts.jsonl", "w", encoding="utf-8") as stream:
            for part in self.pieces:
                values = {name: value for name, value in vars(part).items() if name != "origin"}
                stream.write(json.dumps({"origin": part.origin, "values": values}) + "\n")

    def restore(self, directory):
        kinds = {"observed": SourcePiece, "generated": GeneratedText}
        self.pieces = [
            kinds[part["origin"]](**part["values"]) for part in lines(directory / "parts.jsonl")
        ]
        return self._change()

    def retract_source(self, root_id, remaining):
        assert root_id not in [piece.root_id for piece in remaining]
        self.pieces = list(remaining)
        return self._change()

    def replace_source(self, root_id, replacement, remaining):
        assert replacement in remaining
        return self.retract_source(root_id, remaining)


class NoReopenAdapterDouble(AdapterDouble):
    def capabilities(self):
        return Capabilities()


class MutatingAdapterDouble(AdapterDouble):
    """질문에 `mutate`가 있으면 답하면서 state를 바꾼다."""

    def ask(self, question, mode):
        answer = super().ask(question, mode)
        if "mutate" in question.question:
            self.pieces.append(GeneratedText("a note"))
        return answer


class LateMutatingAdapterDouble(AdapterDouble):
    """질문이 끝난 뒤, 다음 digest를 재기 전에 state가 바뀐다."""

    def state_digest(self):
        digest = super().state_digest()
        if getattr(self, "asked", False):
            self.asked = False
            self.pieces.append(GeneratedText("a note"))
        return digest

    def ask(self, question, mode):
        self.asked = True
        return super().ask(question, mode)


class SummaryAdapterDouble(AdapterDouble):
    """투입이 끝나면 만든 글을 저장한다."""

    def end_feed(self):
        text = self.backend.generate("Summarize the pieces.", max_new_tokens=40).text
        self.pieces.append(GeneratedText(text, tuple(p.root_id for p in self.pieces)))
        return self._change()


class EagerAdapterDouble(AdapterDouble):
    """여는 중에 모델을 부른다."""

    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        backend.generate("warm up", max_new_tokens=1)


class QuietEagerAdapterDouble(AdapterDouble):
    """여는 중에 모델을 부르고 예외를 삼킨다."""

    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        try:
            backend.generate("warm up", max_new_tokens=1)
        except ContractError:
            pass


class StubbornAdapterDouble(AdapterDouble):
    """예산의 예외를 삼키고 답한다."""

    def ask(self, question, mode):
        try:
            return super().ask(question, mode)
        except ContractError:
            return Answer("", None, "hold")


class FailingAdapterDouble(AdapterDouble):
    """글에 `break`가 있으면 넣다가, 답하다가 예외를 낸다."""

    def feed_piece(self, piece):
        if "break" in piece.text:
            raise RuntimeError("the adapter broke")
        return super().feed_piece(piece)

    def ask(self, question, mode):
        if "break" in question.question:
            raise RuntimeError("the adapter broke")
        return super().ask(question, mode)


class OpeningAdapterDouble(AdapterDouble):
    """질문이 파일의 경로다. 그 파일을 읽어 답한다. 열지 못하면 예외가 그대로 나간다."""

    def ask(self, question, mode):
        return Answer(Path(question.question).read_text(), None, "hold")


class ToolAdapterDouble(AdapterDouble):
    """질문마다 도구를 한 번 부르고 모델을 한 번 부른다."""

    def ask(self, question, mode):
        self.meter.tool_call("search", argument_bytes=4, result_bytes=9, wall_ms=1.0)
        return super().ask(question, mode)


class NoisyAdapterDouble(AdapterDouble):
    """Python의 print와 file descriptor 1로 표준 출력에 글을 쓴다."""

    def ask(self, question, mode):
        print("noise from print", flush=True)
        os.write(1, b"noise from the descriptor\n")
        return super().ask(question, mode)


class FailingSaveAdapterDouble(AdapterDouble):
    """조각이 셋이면 파일을 쓰다가 예외를 낸다."""

    def save(self, directory):
        super().save(directory)
        if len(self.pieces) == 3:
            raise RuntimeError("the adapter broke")


class ForgetfulAdapterDouble(AdapterDouble):
    """복원하면서 마지막 조각을 빠뜨린다."""

    def restore(self, directory):
        super().restore(directory)
        self.pieces.pop()
        return self._change()


class SummingAdapterDouble(AdapterDouble):
    """투입이 끝날 때마다 만든 글을 더한다. bytes는 `sizes`의 차례대로이고(시험이 정한다) 다 쓰면
    더하지 않는다. 모델은 부르지 않는다."""

    sizes: list[int] = []

    def end_feed(self):
        if self.sizes:
            self.pieces.append(GeneratedText("s" * self.sizes.pop(0)))
        return self._change()


class DiffAdapterDouble(AdapterDouble):
    """조각의 목록을 준다. 글에 `mutate`가 있는 조각이 있으면 주면서 state를 바꾼다."""

    def capabilities(self):
        return Capabilities(reopen_feed=True, diff=True)

    def diff(self):
        texts = [part.text for part in self.pieces]
        if any("mutate" in text for text in texts):
            self.pieces.append(GeneratedText("a note"))
        return {"added": texts}


class ReachingAdapterDouble(DiffAdapterDouble):
    """이름이 `where`인 method에 들어가자마자 `reach`를 부른다. 둘 다 시험이 정한다.

    `quiet`이면 계약의 예외를 삼킨다. `reach`는 state를 바꾸기 앞이다. open_session만은 backend와
    계량기를 받은 뒤다.
    """

    where: str | None = None
    quiet = False

    def reach(self):
        raise NotImplementedError

    def _enter(self, name):
        if name != self.where:
            return
        try:
            self.reach()
        except ContractError:
            if not self.quiet:
                raise

    def open_session(self, spec, backend, meter):
        super().open_session(spec, backend, meter)
        self._enter("open_session")

    def capabilities(self):
        self._enter("capabilities")
        return super().capabilities()

    def arm_manifest(self):
        self._enter("arm_manifest")
        return super().arm_manifest()

    def state_digest(self):
        self._enter("state_digest")
        return super().state_digest()

    def feed_piece(self, piece):
        self._enter("feed_piece")
        return super().feed_piece(piece)

    def end_feed(self):
        self._enter("end_feed")
        return super().end_feed()

    def retract_source(self, root_id, remaining):
        self._enter("retract_source")
        return super().retract_source(root_id, remaining)

    def replace_source(self, root_id, replacement, remaining):
        self._enter("replace_source")
        return super().replace_source(root_id, replacement, remaining)

    def ask(self, question, mode):
        self._enter("ask")
        return super().ask(question, mode)

    def save(self, directory):
        self._enter("save")
        super().save(directory)

    def restore(self, directory):
        self._enter("restore")
        return super().restore(directory)

    def diff(self):
        self._enter("diff")
        return super().diff()


def note(adapter) -> None:
    """군이 몰래 바꾸는 state: 만든 글 9 bytes가 더 든다."""
    adapter.pieces.append(GeneratedText("nine more"))


def lose(adapter) -> None:
    """다음 state_digest 한 번이 예외로 끝난다."""
    adapter.lost = True


class DriftingAdapterDouble(ReachingAdapterDouble):
    """계약에 없는 때에 state가 바뀌거나 digest를 잃는 군. 그때와 할 일은 시험이 정한다.

    `after`의 맨 앞이 (method의 이름, 할 일)이다. 그 method가 끝난 바로 뒤에(예외로 끝났어도) 한 번
    하고 뺀다: `state_digest`의 뒤면 지금의 값을 준 다음에 바뀐다. 불린 method의 이름은 `called`에
    차례로 남는다. 둘 다 `drifting`이 시험마다 새로 둔다.
    """

    after: list = []
    called: list = []
    lost = False

    def _enter(self, name):
        self.called.append(name)
        if name == "state_digest" and self.lost:
            self.lost = False
            raise RuntimeError("the adapter broke")
        super()._enter(name)

    def _leave(self, name):
        if self.after and self.after[0][0] == name:
            self.after.pop(0)[1](self)

    def state_digest(self):
        try:
            return super().state_digest()
        finally:
            self._leave("state_digest")

    def save(self, directory):
        try:
            super().save(directory)
        finally:
            self._leave("save")

    def diff(self):
        try:
            return super().diff()
        finally:
            self._leave("diff")


def drifting(monkeypatch) -> type[DriftingAdapterDouble]:
    """그 시험만의 `after`와 `called`를 가진 DriftingAdapterDouble."""
    for name in ("after", "called"):
        monkeypatch.setattr(DriftingAdapterDouble, name, [])
    return DriftingAdapterDouble


class FailingRestoreAdapterDouble(DriftingAdapterDouble):
    """정한 번째로 받은 복원만 예외로 끝난다. `failing`은 `failing_restore`가 시험마다 둔다.

    그 값은 (몇 번째, 저장본의 state를 적용한 뒤인가, 올릴 예외)다. 적용하기 앞이면 군의 state는
    그대로다. 어느 쪽이든 부른 쪽이 받는 것은 그 예외뿐이다.
    """

    failing: tuple[int, bool, Exception] | None = None

    def restore(self, directory):
        number, applied, error = self.failing
        fails = self.called.count("restore") + 1 == number
        if fails and not applied:
            self._enter("restore")
            raise error
        change = super().restore(directory)
        if fails:
            raise error
        return change


def failing_restore(
    monkeypatch, number, error, *, applied=True
) -> type[FailingRestoreAdapterDouble]:
    """`number`번째 복원에서 `error`를 올리는 군. `called`는 그 시험만의 것이다."""
    drifting(monkeypatch)
    monkeypatch.setattr(FailingRestoreAdapterDouble, "failing", (number, applied, error))
    return FailingRestoreAdapterDouble


class NestedAdapterDouble(DriftingAdapterDouble):
    """조각은 저장본의 아래 폴더 `deep`에, 그 수는 맨 위의 `count.txt`에 쓴다."""

    def save(self, directory):
        (directory / "count.txt").write_text(f"{len(self.pieces)}\n")
        (directory / "deep").mkdir()
        super().save(directory / "deep")

    def restore(self, directory):
        return super().restore(directory / "deep")


class StoreAdapterDouble(DriftingAdapterDouble):
    """sleep과 store의 능력이 있는 군. 조각마다 항목 하나를 갖고, 항목의 id는 조각의 것이다.

    항목은 float32 `floats`개의 크기만 있고 텐서는 없다. 층의 자리는 저장본에 들고 state digest에는 들지
    않는다. Sleep은 만든 글 `dream`을 더한다. `extra`는 다음에 재는 state의 크기에 얹는 bytes다. 실패의
    자리는 `where`로 정한다: `sleep`이나 store의 action이다. 조회가 함께 주는 크기와 기록은 틀린 것이다.
    """

    floats = 16
    dream = "a dream"

    def capabilities(self):
        return Capabilities(sleep=True, store=True, diff=True, reopen_feed=True)

    def open_session(self, spec, backend, meter):
        self.layers, self.extra = {}, 0
        super().open_session(spec, backend, meter)

    def _change(self):
        found = [part.piece_id for part in self.pieces if part.origin == "observed"]
        self.layers = {item: self.layers.get(item, "resident") for item in found}
        change = super()._change()
        held = {layer: 4 * self.floats * list(self.layers.values()).count(layer)
                for layer in STORE_LAYERS}  # fmt: skip
        return StateChange(
            replace(change.size, state_bytes=change.size.state_bytes + self.extra, store_bytes=held)
        )

    def _move(self, item_id, target):
        source = self.layers[item_id]
        if source != target:
            self.layers[item_id] = target
            self.meter.store_move(
                source=source, target=target, moved_bytes=4 * self.floats, wall_ms=1.0
            )

    def store(self, action, item_id=None):
        self._enter(action)
        if action != "ls" and item_id not in self.layers:
            raise ContractError(BAD_REQUEST, "no such item")
        if action in ("offload", "load"):
            self._move(item_id, "lowered" if action == "offload" else "resident")
            change, trace = self._change(), {"moved": item_id}
        else:
            change, trace = StateChange(StateSize(state_bytes=999)), {"read": action}
        shown = self.layers if action == "ls" else [item_id]
        items = [{"item_id": name, "layer": self.layers[name]} for name in shown]
        return items, replace(change, trace=trace)

    def sleep(self):
        self._enter("sleep")
        self._dream()
        return replace(self._change(), trace={"slept": True})

    def _dream(self):
        self.pieces.append(GeneratedText(self.dream))

    def retract_source(self, root_id, remaining):
        self.layers = {}  # 처음부터 다시 넣은 것과 같다
        return super().retract_source(root_id, remaining)

    def save(self, directory):
        super().save(directory)
        (directory / "layers.json").write_text(json.dumps(self.layers))

    def restore(self, directory):
        self.layers = json.loads((directory / "layers.json").read_text())
        return super().restore(directory)


class LayeredStoreAdapterDouble(StoreAdapterDouble):
    """층의 자리도 state digest에 든다."""

    def state_digest(self):
        return digest_state({"rest": super().state_digest(), "layers": self.layers})


class LoweringAdapterDouble(StoreAdapterDouble):
    """Sleep이 항목을 모두 내리기만 한다. state digest는 그대로다."""

    def _dream(self):
        for item_id in self.layers:
            self._move(item_id, "lowered")


class NoReopenStoreAdapterDouble(StoreAdapterDouble):
    def capabilities(self):
        return Capabilities(sleep=True, store=True, diff=True)


class ProbeAdapterDouble(StoreAdapterDouble):
    """state의 복사본에 묻는 군. 복사본은 부를 때마다 만들고, 질문마다 생성이 한 번이다.

    실패의 자리는 `where`의 `fork_probe`다: 원래의 state를 든 채 `reach`를 부른다. `shape`은 답의 목록을
    바꾸고, `clock`이 있으면 문항마다 `probe_ms`가 지난다. 셋 다 시험이 정한다.
    """

    shape = staticmethod(list)
    clock: ClockDouble | None = None
    probe_ms = 0

    def capabilities(self):
        return Capabilities(fork_probe=True, sleep=True, store=True, diff=True, reopen_feed=True)

    def fork_probe(self, questions, mode):
        self._enter("fork_probe")
        copied = copy.copy(self)
        copied.pieces = list(self.pieces)
        answers = [AdapterDouble.ask(copied, question, mode) for question in questions]
        if self.clock is not None:
            self.clock.advance(self.probe_ms * len(questions))
        return self.shape(answers)


class CheckpointAdapterDouble(AdapterDouble):
    """학습된 것을 받는 군. 받은 `SessionSpec`은 `specs`에 차례로 남는다(시험마다 새로 둔다)."""

    specs: list = []

    def open_session(self, spec, backend, meter):
        self.specs.append(spec)
        super().open_session(spec, backend, meter)


def drift(client, act=note) -> str:
    """status가 digest를 준 바로 뒤에 `act`를 한다. 그 digest를 돌려준다."""
    DriftingAdapterDouble.after.append(("state_digest", act))
    digest = client.digest()
    assert DriftingAdapterDouble.after == []
    return digest


def die(*args, **kwargs):
    """이 프로세스를 그 자리에서 강제로 끝낸다. 정리하는 코드는 돌지 않는다."""
    os.kill(os.getpid(), signal.SIGKILL)


class DyingAdapterDouble(AdapterDouble):
    """두 번째 save가 `step`에 이르면 자기 프로세스를 강제로 끝낸다.

    `before`, `half`, `after`는 어댑터가 임시 폴더에 쓰기 앞, 도중, 뒤다. `fsync`, `rename`,
    `replace`는 그 뒤에 runtime이 처음 부르는 `os`의 그 함수이고(부르기 앞에서 죽는다),
    `replaced`는 manifest를 바꾼 바로 뒤다.
    """

    STEPS = ("before", "half", "after", "fsync", "rename", "replace", "replaced")
    step = None
    saves = 0

    def save(self, directory):
        self.saves += 1
        dying = self.saves == 2
        if dying and self.step == "before":
            die()
        if dying and self.step == "half":
            (directory / "parts.jsonl").write_text('{"origin": "obs')
            die()
        super().save(directory)
        if dying and self.step == "after":
            die()
        if dying and self.step == "replaced":
            replace_file = os.replace
            os.replace = lambda *args: die(replace_file(*args))
        elif dying:
            setattr(os, self.step, die)


def table(adapter: type[AdapterDouble]) -> dict[str, str]:
    """`serve`의 `groups`에 넘기는 등록표."""
    return {"transformer": f"{adapter.__module__}:{adapter.__qualname__}"}


# --- 저장 장치의 한때의 실패 ------------------------------------------------------------------


class Fault:
    """경로 하나에 하는 일을 세고, 그 가운데 `number`번째 한 번만 OSError(EIO)로 끝낸다.

    `number`가 0이면 세기만 하고 None이면 늘 실패한다. `met`은 그 일을 한 횟수, `failed`는 실패한
    횟수다. 폴더의 file descriptor로 여는 것(`shutil.rmtree`)은 세지 않는다.
    """

    def __init__(self, path, number: int | None):
        self.path, self.number = str(path), number
        self.met = self.failed = 0

    def meet(self, path) -> None:
        if isinstance(path, int) or os.fsdecode(path) != self.path:
            return
        self.met += 1
        if self.number is None or self.number == self.met:
            self.failed += 1
            raise OSError(errno.EIO, "the disk broke")


def _fault(monkeypatch, path, number, owner, *names) -> Fault:
    fault = Fault(path, number)

    def wrap(call):
        def wrapped(path=".", *args, **kwargs):
            fault.meet(path)
            return call(path, *args, **kwargs)

        return wrapped

    for name in names:
        monkeypatch.setattr(owner, name, wrap(getattr(owner, name)))
    return fault


def fault_on_open(monkeypatch, folder, number) -> Fault:
    """그 폴더를 여는 일. 구현이 `os.scandir`과 `os.listdir` 가운데 어느 것을 쓰든 걸린다."""
    return _fault(monkeypatch, folder, number, os, "scandir", "listdir")


def fault_on_read(monkeypatch, path, number) -> Fault:
    """그 파일을 `Path.read_bytes`로 읽는 일."""
    return _fault(monkeypatch, path, number, Path, "read_bytes")


def fault_on_lstat(monkeypatch, path, number) -> Fault:
    """그 이름이 있는지 묻는 일(`os.lstat`). 열 때 경로를 푸는 `real_path`의 것도 든다."""
    return _fault(monkeypatch, path, number, os, "lstat")


def fault_on_readlink(monkeypatch, path, number) -> Fault:
    """그 link가 가리키는 것을 읽는 일."""
    return _fault(monkeypatch, path, number, os, "readlink")


class _Entry:
    """`os.DirEntry`의 자리. 종류를 묻는 일만 `fault`가 센다."""

    def __init__(self, entry, fault):
        self._entry, self._fault = entry, fault

    def __getattr__(self, name):
        if name in ("is_dir", "is_file", "is_symlink"):
            self._fault.meet(self._entry.path)
        return getattr(self._entry, name)


class _Entries:
    """`os.scandir`이 준 것의 자리."""

    def __init__(self, entries, fault):
        self._entries, self._fault = entries, fault

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self._entries.close()

    def __iter__(self):
        return self

    def __next__(self):
        return _Entry(next(self._entries), self._fault)


def fault_on_kind(monkeypatch, path, number) -> Fault:
    """`os.scandir`이 준 그 항목에 종류를 묻는 일. 폴더를 읽을 때 종류를 주지 않는 파일 시스템의 실패다."""
    fault, scandir = Fault(path, number), os.scandir
    monkeypatch.setattr(os, "scandir", lambda folder=".": _Entries(scandir(folder), fault))
    return fault


def every_time(story) -> None:
    """`story(0)`은 실패 없이 돌고 그 일을 한 횟수를 준다. 그 횟수까지 k번째만 실패하는 `story(k)`를 돌린다.

    한 번도 하지 않은 일이면 시험이 보는 것이 없으므로 실패다.
    """
    met = story(0)
    assert met > 0
    for number in range(1, met + 1):
        story(number)


# --- 요청 -----------------------------------------------------------------------------------


class ClockDouble:
    """시험이 손으로 움직이는 단조 시계."""

    def __init__(self):
        self.ns = 0

    def __call__(self):
        return self.ns

    def advance(self, ms):
        self.ns += int(ms * 1_000_000)


def world_config(*counts, rendering="doc", **changes) -> RunConfig:
    """누적 조각 수가 `counts`인 칸들(작은 것부터)의 설정."""
    return RunConfig.from_record(
        {
            "rendering": rendering,
            "tiers": [
                {"tier": tier, "pieces": count}
                for tier, count in zip(TIERS, counts, strict=False)
            ],
            "world": {
                "generator_version": "g1",
                "world_sha256": HASH,
                "split_id": "dev",
                "seal_manifest_sha256": None,
                "reference_tokenizer_sha256": HASH,
            },
            **changes,
        }
    )


def start_payload(root: Path, *, run_id="r1", budget=None, seeds=None, **changes) -> dict:
    return {
        "group": "transformer",
        "base": f"local:{MODEL}",
        "arm": "ctx-full",
        "state_dir": str(root / "state" / run_id),
        "run_dir": str(root / "runs" / run_id),
        "device": "cpu",
        "dtype": "float32",
        "served_w": 2048,
        "seeds": {**dict.fromkeys(SEEDS), "world_seed": 1, "harness_seed": 5, **(seeds or {})},
        "budget": {**dict.fromkeys(BUDGET_KEYS), **(budget or {})},
        **changes,
    }


def piece(number: int, text: str | None = None, kind="doc") -> dict:
    return {
        "kind": kind,
        "text": text or f"Piece {number}.",
        "session": "s1",
        "seq": number,
        "piece_id": f"p{number}",
    }


def question(item_id: str, text="What happened?") -> dict:
    return {"item_id": item_id, "question": text}


class Client:
    """요청 한 줄을 보내고 응답 한 줄을 읽는다. 응답은 계약의 검사를 거친다."""

    def __init__(self, stdin, stdout):
        self._stdin, self._stdout = stdin, stdout
        self._count = 0

    def raw(self, line: bytes) -> dict:
        self._stdin.write(line)
        self._stdin.flush()
        return decode_line(self._stdout.readline())

    def send(self, op: str, payload: dict | None = None) -> Response:
        self._count += 1
        request = Request(f"q{self._count}", op, payload or {})
        return Response.from_record(self.raw(encode_line(request)), request)

    def ok(self, op: str, payload: dict | None = None) -> dict:
        response = self.send(op, payload)
        assert response.error is None, response.error
        return response.data

    def refused(self, op: str, payload: dict | None = None) -> str:
        """오류 코드."""
        response = self.send(op, payload)
        assert response.error is not None, op
        return response.error.code

    # 짧은 이름
    def feed(self, *numbers: int, reopen=False) -> dict:
        extra = {"reopen": True} if reopen else {}
        return self.ok("experience_add", {"pieces": [piece(n) for n in numbers], **extra})

    def ask(self, item_id: str, text="What happened?") -> dict:
        return self.ok("ask", {**question(item_id, text), "mode": "gen"})

    def digest(self) -> str:
        return self.ok("status")["session"]["state_digest"]


@contextmanager
def running(**arguments):
    """대역으로 도는 `serve`와 이어진 `Client`. 나갈 때 입력을 닫고 thread가 끝나기를 기다린다.

    `arguments`의 `adapter`는 어댑터 class이고 나머지는 `serve`의 인자다. 끝난 뒤의
    `client.exit_code`가 `serve`의 값이다.
    """
    given = {
        "groups": table(arguments.pop("adapter", AdapterDouble)),
        "open_backend": OpenBackendDouble(),
        "code_state": CODE,
        "utc_now": lambda: UTC,
        **arguments,
    }
    ends = [os.pipe(), os.pipe()]
    theirs_in, ours_out = os.fdopen(ends[0][0], "rb"), os.fdopen(ends[0][1], "wb")
    ours_in, theirs_out = os.fdopen(ends[1][0], "rb"), os.fdopen(ends[1][1], "wb")
    client = Client(ours_out, ours_in)
    failures = []

    def work():
        try:
            client.exit_code = serve(theirs_in, theirs_out, **given)
        except BaseException as error:
            failures.append(error)
        finally:
            theirs_out.close()

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    try:
        yield client
    finally:
        ours_out.close()
        thread.join(60)
        ours_in.close()
        theirs_in.close()
    assert not thread.is_alive()
    if failures:
        raise failures[0]


# --- run 폴더 읽기 ---------------------------------------------------------------------------


def lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def metrics(root: Path, run_id="r1") -> list[dict]:
    return parse_metrics((root / "runs" / run_id / "metrics.jsonl").read_bytes())


def events(root: Path, name=None) -> list[dict]:
    """이벤트 전부, 또는 그 이름의 것."""
    found = lines(root / "runs/r1/events.jsonl")
    return [event for event in found if name in (None, event["event"])]


def done(root: Path, run_id="r1") -> dict:
    return read_done(root / "runs" / run_id)


def invalid(root: Path) -> list[str]:
    """중단하지 않고 INVALID로 끝난 run의 까닭들. 차례대로다."""
    assert events(root, "suspend") == [] and events(root)[-1]["event"] == "end"
    end = done(root)
    assert end["status"] == "INVALID"
    return end["reason"].split("; ")


def ended_ok(root: Path) -> None:
    """run이 OK로 닫혔고 장부에 붙는 줄도 OK다."""
    end = done(root)
    assert (end["status"], end["reason"]) == ("OK", None)
    line = append_run_line(root / "ledger.tsv", root / "runs/r1", phase="P0-1")
    assert line["status"] == "OK"


def go_on_and_close(client: Client, root: Path) -> None:
    """칸이 하나인 중단된 run을 잇고, 저장본을 복원하고, 질문 하나를 한 다음 OK로 닫는다."""
    client.ok("session_start", start_payload(root))
    client.ok("restore")
    client.ok("end_feed")
    client.ask("i2")
    client.ok("shutdown")
    ended_ok(root)


def end_well(client: Client, root: Path, config: RunConfig, **arguments) -> None:
    """칸이 하나인 run의 투입을 끝내고 질문 하나를 한 다음 shutdown한다. 그 run은 OK로 닫힌다.

    `config`는 그 세션의 설정이다. 중단 설정이면 여기서 중단되고, 닫는 설정의 다른 세션이 이어서
    닫는다. `arguments`는 그 세션의 `running`에 준다.
    """
    client.ok("end_feed")
    client.ask("i1")
    client.ok("shutdown")
    if config.on_shutdown == "suspend":
        assert events(root)[-1]["event"] == "suspend"
        with running(config=replace(config, on_shutdown="close"), **arguments) as other:
            go_on_and_close(other, root)
    else:
        ended_ok(root)


def tree(folder: Path) -> dict[str, bytes | None]:
    """폴더 안의 모든 것. 파일은 내용, 그 밖의 것은 None이다."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
        for path in folder.rglob("*")
    }


def unwritable(monkeypatch, name: str) -> None:
    """그 이름의 이벤트의 줄만 쓰지 못하게 한다."""
    append = records.append_event

    def append_event(run_dir, event, at, **fields):
        if event == name:
            raise OSError("no space left")
        append(run_dir, event, at, **fields)

    monkeypatch.setattr(records, "append_event", append_event)


def calls(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row["row_type"] == "call"]


# --- 자식 프로세스 -----------------------------------------------------------------------------


def write_config(folder: Path, *counts: int, on_shutdown="close") -> str:
    """`world_config(*counts, on_shutdown=…)`와 같은 설정의 파일."""
    config = world_config(*counts)
    record = {
        "on_shutdown": on_shutdown,
        "rendering": config.rendering,
        "tiers": [{"tier": tier.name, "pieces": tier.pieces} for tier in config.tiers],
        "world": dict(config.world),
    }
    path = folder / "config.json"
    path.write_text(json.dumps(record))
    return str(path)


DOUBLE_RUNTIME = [sys.executable, "-m", "tests.p0.runtime_doubles"]


@contextmanager
def child(argv: list[str], folder: Path):
    """`folder`에서 자식 프로세스로 도는 runtime과 이어진 `Client`.

    끝난 뒤의 `client.exit_code`, `client.rest`(읽지 않고 남은 표준 출력), `client.stderr`가 그
    프로세스의 것이다. 나갈 때 입력을 닫고 기다린다. 1분 안에 끝나지 않으면 이 프로세스만 죽인다.
    """
    root = str(Path(fcl.__file__).resolve().parents[1])
    environ = {**os.environ, "PYTHONPATH": root, "PYTHONDONTWRITEBYTECODE": "1"}
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            argv, cwd=folder, env=environ,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
        )  # fmt: skip
        client = Client(process.stdin, process.stdout)
        client.pid = process.pid
        try:
            yield client
        finally:
            process.stdin.close()
            try:
                client.exit_code = process.wait(60)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            finally:
                client.rest = process.stdout.read()
                process.stdout.close()
                errors.seek(0)
                client.stderr = errors.read().decode()


def kill(client: Client) -> None:
    """`child`가 띄운 그 프로세스만 강제로 끝내고, 끝날 때까지 기다린다(거두는 것은 `child`다)."""
    os.kill(client.pid, signal.SIGKILL)
    os.waitid(os.P_PID, client.pid, os.WEXITED | os.WNOWAIT)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.p0.runtime_doubles")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--adapter", default="AdapterDouble")
    parser.add_argument("--die", choices=DyingAdapterDouble.STEPS)
    options = parser.parse_args()
    if options.die:
        # 등록표는 이 파일을 다시 import한다. 어댑터는 `__main__`이 아니라 그 모듈의 class다
        imported = importlib.import_module("tests.p0.runtime_doubles")
        imported.DyingAdapterDouble.step = options.die
    code = serve(
        sys.stdin.buffer,
        claim_stdout(),
        config=options.config and read_config(options.config),
        # 이 파일은 `__main__`으로 돌므로 등록표가 부르는 이름을 그대로 적는다
        groups={"transformer": f"tests.p0.runtime_doubles:{options.adapter}"},
        open_backend=OpenBackendDouble(),
        code_state=CODE,
    )
    loaded = sorted(n for n in sys.modules if n.startswith(("fcl.bench", "fcl.model")))
    print(json.dumps(loaded), file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())

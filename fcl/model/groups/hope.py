"""HOPE 재구성의 hope-nosleep. 빠른 가지 하나에 증강 없이 쓴다(D-85, D-83).

질문은 시험대의 base와 같은 요청을 쓰고 답하는 동안 빠른 가지를 얹는다.
철회와 교체는 남은 조각을 빈 가지부터 다시 쓰므로 조각마다 k_w step이 든다.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import asdict, fields, replace
from pathlib import Path

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts.adapter import (
    Answer,
    Backend,
    Capabilities,
    GroupAdapter,
    LowRankDelta,
    Meter,
    SessionSpec,
    SourcePiece,
    StateChange,
    StateSize,
    digest_state,
)
from fcl.contracts.clock import Mark, process_clock_id
from fcl.contracts.errors import ARM_NOT_AVAILABLE, ContractError, FormatError
from fcl.contracts.files import Question
from fcl.model.contracts import arms
from fcl.model.contracts.clocks import (
    Clocks,
    Experience,
    OptimizerStep,
    RecursionIndex,
    SleepIndex,
    TokenPosition,
)
from fcl.model.groups.fast import PROVISIONAL, FastState, WriteRule, rebuild, write_piece

GROUP = "hope"
ARM = "hope-nosleep"


def repro_tag(rule: WriteRule, model_record: Mapping) -> str:
    """빠른 가지의 갱신식과 기반에 따른 재현 수준 태그."""
    cms = "2" if rule.k_w == 1 else "1(반복 적용)"
    return (
        f"Hope-Attention형{{NMM:0, CMS:{cms}, SM:0}} + Sleep[없음]{{KS:0, DR:0}} "
        f"/ base={model_record['id']}@{model_record['revision']} "
        "/ fn=exact / grad=없음 / code=own / scale=0"
    )


class HopeAdapter(GroupAdapter):
    """조각마다 빠른 가지에 쓰고 그 가지로 질문에 답한다."""

    def __init__(self, rule: WriteRule = PROVISIONAL):
        self._rule = rule

    def open_session(self, spec: SessionSpec, backend: Backend, meter: Meter) -> None:
        if spec.group != GROUP:
            raise FormatError("the group of this adapter must be hope")
        if spec.arm == "hope":
            raise ContractError(ARM_NOT_AVAILABLE, "arm 'hope' needs Sleep")
        if spec.arm != ARM:
            raise FormatError("the arm of this adapter must be hope-nosleep")
        if spec.checkpoint is not None:
            raise FormatError("hope-nosleep does not read a checkpoint")

        if not isinstance(self._rule, WriteRule):
            raise FormatError("write rule must be a WriteRule")
        rule = WriteRule(**{
            item.name: getattr(self._rule, item.name, None) for item in fields(WriteRule)
        })

        reader = TransformerAdapter()
        reader.open_session(
            replace(spec, group="transformer", arm="base", checkpoint=None), backend, meter
        )
        common = {
            name: value for name, value in reader.arm_manifest().items()
            if name not in ("arm", "context")
        }
        manifest = arms.arm_manifest(
            ARM,
            {
                **common,
                **asdict(rule),
                "ol1_checkpoint_id": None,
                "ol1_checkpoint_sha256": None,
                "repro_tag": repro_tag(rule, backend.model_record),
            },
        )
        if unset := arms.check_manifest(manifest):
            raise FormatError(f"hope-nosleep settings are unset: {', '.join(unset)}")

        self._session_rule = rule
        self._reader, self._backend, self._meter = reader, backend, meter
        self._manifest = manifest
        self._state = FastState()
        self._records: list[dict] = []
        self._worked = False
        self._restored_feed_end = False

    def capabilities(self) -> Capabilities:
        return Capabilities(reopen_feed=True)

    def arm_manifest(self) -> Mapping:
        return deepcopy(self._manifest)

    def _change(self) -> StateChange:
        return StateChange(StateSize(state_bytes=self._state.bytes))

    def drain_records(self) -> Sequence[Mapping]:
        """쌓인 기록을 순서대로 내주고 비운다."""
        records, self._records = self._records, []
        return records

    def _record(self, kind: str, **fields) -> None:
        state = self._state
        clocks = Clocks(
            experience=Experience(len(set(state.received))),
            token=TokenPosition(f"write-{state.updates}", state.read),
            recursion=RecursionIndex(0),
            optimizer=OptimizerStep(state.updates),
            sleep=SleepIndex(0),
            wall=Mark(process_clock_id(), time.monotonic_ns()),
        )
        seq = state.seq + 1
        self._records.append({"record_type": kind, "seq": seq, "clocks": clocks.to_record(), **fields})
        self._state = replace(state, seq=seq)

    def _begin_records(self) -> None:
        if self._state.seq == 0:
            self._record("arm", manifest=self.arm_manifest(), root_ids=[])

    def _writes_since(self, updates: int) -> list[dict]:
        steps = self._state.updates - updates
        if not steps:
            return []
        return [{
            "item_id": None,
            "version": None,
            "steps": steps,
            "kept": True,
            "source_root_ids": list(self._state.live),
        }]

    def feed_piece(self, piece: SourcePiece) -> StateChange:
        self._worked = True
        self._restored_feed_end = False
        self._begin_records()
        updates = self._state.updates
        self._state, tflop = write_piece(
            self._backend, self._meter, self._session_rule, self._state, piece
        )
        self._record(
            "piece", piece_id=piece.piece_id, root_id=piece.root_id, judged=[],
            writes=self._writes_since(updates), loads=[], replies=[], tflop=tflop,
        )  # fmt: skip
        return self._change()

    def end_feed(self) -> StateChange:
        if self._restored_feed_end:
            # 이어받으며 받은 알림에는 장부의 state 행이 없다.
            self._restored_feed_end = False
            return self._change()
        self._worked = True
        self._begin_records()
        self._state = replace(self._state, fed=True)
        self._record("feed-end", writes=[], loads=[], tflop=0)
        return self._change()

    def _rebuild(
        self, remaining: Sequence[SourcePiece], *, root_id: str, replacement_root_id: str | None = None
    ) -> StateChange:
        self._worked = True
        self._restored_feed_end = False
        self._begin_records()
        updates = self._state.updates
        self._state, tflop = rebuild(
            self._backend, self._meter, self._session_rule, self._state, remaining
        )
        self._record(
            "rebuild", root_id=root_id, replacement_root_id=replacement_root_id,
            writes=self._writes_since(updates), tflop=tflop,
        )  # fmt: skip
        return self._change()

    def retract_source(self, root_id: str, remaining: Sequence[SourcePiece]) -> StateChange:
        return self._rebuild(remaining, root_id=root_id)

    def replace_source(
        self, root_id: str, replacement: SourcePiece, remaining: Sequence[SourcePiece]
    ) -> StateChange:
        return self._rebuild(remaining, root_id=root_id, replacement_root_id=replacement.root_id)

    def ask(self, question: Question, mode: str) -> Answer:
        self._worked = True
        self._restored_feed_end = False
        self._begin_records()
        branch = self._state.branch
        if branch is None:
            answer = self._reader.ask(question, mode)
        else:
            self._backend.attach_delta("fast", LowRankDelta(branch))
            try:
                answer = self._reader.ask(question, mode)
            finally:
                self._backend.detach_delta("fast")
        self._record(
            "question", item_id=question.item_id, candidates=[], confidence=None,
            loads=[], loops=0, reply=None,
        )  # fmt: skip
        return answer

    def save(self, directory: Path) -> None:
        self._begin_records()
        self._state.save(directory)

    def restore(self, directory: Path) -> StateChange:
        restored = FastState.load(directory, self._backend.spec.device)
        self._restored_feed_end = restored.fed and not self._worked
        self._state = replace(restored, seq=max(restored.seq, self._state.seq))
        return self._change()

    def state_digest(self) -> str:
        return digest_state({"fast": self._state.digest_part()})

    def fork_probe(self, questions: Sequence[Question], mode: str) -> Sequence[Answer]:
        return super().fork_probe(questions, mode)

    def diff(self) -> Mapping:
        return super().diff()

    def sleep(self) -> StateChange:
        return super().sleep()

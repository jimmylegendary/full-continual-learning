"""transformer 군의 어댑터(`registry.GROUP_ADAPTERS`, docs/22 C5, docs/18 §4·§10.1).

arm마다 설정(`manifest.py`)과 context를 만드는 함수가 있다.

**state.** 유효한 조각의 순서 있는 버퍼 하나다. 철회와 교체는 runtime이 남은 조각을 주면 버퍼를 그것으로
바꾼다. `ctx-compact`은 이 버퍼와 투입 중 만든 누적 요약을 함께 저장하고 철회나 교체 뒤 요약을 다시
만든다. 답하면서 state를 바꾸지 않고, 답하면서 만든 값은 state에 들지 않는다.
`ctx-full`은 조각 하나를 빼면 모든 문항의 prompt가 바뀐다. 그래서 「그 조각과
무관한 문항의 답은 그대로다」는 보장이 아니라 재서 보고할 값이다.

**답.** 요청의 글은 `carry.request_parts`가 만든다. 입력(chat template 적용 뒤)과 답의 여유(최대 출력
token)의 합이 served W를 넘으면 부르지 않고 `unavailable`로 답한다. 생성하는 두 방식은 형식 실패면
한 번 다시 묻는다(다시 묻는 글이 넘치면 묻지 않고 첫 답을 둔다). choice-pmi는 생성 없이 조건부와
사전의 log 확률만 준다: 선택지를 고르는 것은 채점의 일이다. 그 여유를 재는 입력은 선택지를 보이지
않는 생성 틀이고, 그 뒤에 긴 후보 때문에 backend가 한도 오류를 내면 그대로 올린다.

계량기에 직접 적는 호출은 없다. 모델 호출은 backend가 스스로 적는다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path

from fcl.bench.arms.carry import request_parts
from fcl.bench.arms import ctx_compact, np0, rag
from fcl.bench.arms.manifest import arm_module, arm_settings
from fcl.bench.arms.rag import BM25Index
from fcl.contracts.adapter import (
    Answer,
    Backend,
    Capabilities,
    GeneratedText,
    GroupAdapter,
    Meter,
    SessionSpec,
    SourcePiece,
    StateChange,
    StateSize,
    digest_state,
)
from fcl.contracts.canon import json_bytes, parse_json, sha256_hex
from fcl.contracts.diagnostic import DIAGNOSTIC_ARMS
from fcl.contracts.errors import BAD_REQUEST, ContractError, FormatError
from fcl.contracts.files import Question
from fcl.contracts.matching import extract_answer_line, is_hold, needs_retry, normalize
from fcl.contracts.prompt import render_retry

PIECES_FILE = "pieces.jsonl"
COMPACT_FILE = "compact.json"


def _amounts(pieces: Sequence[SourcePiece]) -> dict:
    return {"pieces": len(pieces), "bytes": sum(len(piece.text.encode()) for piece in pieces)}


class TransformerAdapter(GroupAdapter):
    """A transformer session with an arm-specific reading context."""

    def capabilities(self) -> Capabilities:
        return Capabilities(diff=True, reopen_feed=True)

    def open_session(self, spec: SessionSpec, backend: Backend, meter: Meter) -> None:
        if spec.checkpoint is not None:  # 받고 쓰지 않으면 manifest가 쓴 것으로 남는다
            raise ContractError(BAD_REQUEST, "the transformer group reads no checkpoint")
        self._arm = spec.arm
        self._backend = backend
        self._chat_template = backend.model_record["chat_template_sha256"] is not None
        self._diagnostic = spec.diagnostic_input
        self._arm_module = arm_module(spec.arm)
        self._np0 = None
        self._tier = "in"
        if (self._diagnostic is not None) != (spec.arm in DIAGNOSTIC_ARMS):
            raise FormatError("a diagnostic arm requires its verified input")
        settings = {}
        if self._diagnostic is not None:
            tokenizer = backend.model_record["tokenizer_sha256"]
            if self._diagnostic.tokenizer_sha256 != tokenizer:
                raise FormatError("diagnostic input: tokenizer SHA-256 differs")
            settings = {"diagnostic": self._diagnostic.seal, "tokenizer_sha256": tokenizer}
        self._settings = arm_settings(spec.arm, self._chat_template, **settings)
        if self._arm_module is np0:
            self._np0 = np0.Np0(backend, chat_template=self._chat_template)
        self._pieces: list[SourcePiece] = []
        self._index = BM25Index() if self._arm_module is rag else None
        self._compactor = ctx_compact.Compactor(backend) if self._arm_module is ctx_compact else None
        self._opened: dict[str, SourcePiece] = {}  # diff의 기준: 열거나 복원한 때의 조각

    def arm_manifest(self) -> Mapping:
        return dict(self._settings)

    # --- state --------------------------------------------------------------------

    def drain_records(self) -> Sequence[Mapping]:
        if self._np0 is not None:
            return self._np0.drain_records()
        return () if self._compactor is None else self._compactor.drain_records()

    def _change(self, made: tuple[GeneratedText, ...] = ()) -> StateChange:
        size = _amounts(self._pieces)
        index_bytes = 0 if self._index is None else self._index.index_bytes
        index_items = 0 if self._index is None else self._index.index_items
        compact_bytes, summary_tokens = 0, 0
        if self._compactor is not None:
            state = self._compactor.state
            compact_bytes = sum(
                len(summary.part.text.encode())
                for summary in (state.committed, state.temporary) if summary is not None
            )
            summary_tokens = state.visible.tokens if state.visible else 0
        return StateChange(
            StateSize(
                state_bytes=size["bytes"] + index_bytes + compact_bytes,
                index_items=index_items,
                records=size["pieces"],
                summary_tokens=summary_tokens,
            ),
            made=made,
        )

    def _replace_live_pieces(self, remaining: Sequence[SourcePiece]) -> StateChange:
        pieces = list(remaining)
        index = BM25Index(pieces) if self._arm_module is rag else None
        made = () if self._compactor is None else self._compactor.rebuild(pieces)
        self._pieces, self._index = pieces, index
        return self._change(made)

    def feed_piece(self, piece: SourcePiece) -> StateChange:
        if self._np0 is not None:
            return self._np0.feed_piece(piece)
        made = () if self._compactor is None else self._compactor.feed(piece, self._pieces)
        self._pieces.append(piece)
        if self._index is not None:
            self._index.add_piece(piece)
        return self._change(made)

    def end_feed(self) -> StateChange:
        if self._np0 is not None:
            return self._np0.end_feed()
        made = () if self._compactor is None else self._compactor.end_feed(self._pieces)
        return self._change(made)

    def retract_source(self, root_id: str, remaining: Sequence[SourcePiece]) -> StateChange:
        if self._np0 is not None:
            return self._np0.retract_source(root_id, remaining)
        return self._replace_live_pieces(remaining)

    def replace_source(
        self, root_id: str, replacement: SourcePiece, remaining: Sequence[SourcePiece]
    ) -> StateChange:
        if self._np0 is not None:
            return self._np0.replace_source(root_id, replacement, remaining)
        return self._replace_live_pieces(remaining)  # 새 조각은 옛 조각의 논리 자리에 들어 있다

    def state_digest(self) -> str:
        if self._np0 is not None:
            return self._np0.state_digest()
        state = {"pieces": self._pieces}
        if self._compactor is not None:
            state["compact"] = self._compactor.state.record(publication=False)
        return digest_state(state)

    def diff(self) -> Mapping:
        """세션을 열거나 복원한 뒤로 더하고 뺀 조각의 수와 bytes."""
        if self._np0 is not None:
            return self._np0.diff()
        now = {piece.root_id: piece for piece in self._pieces}
        return {
            "added": _amounts([now[root] for root in now if root not in self._opened]),
            "removed": _amounts([self._opened[root] for root in self._opened if root not in now]),
        }

    def save(self, directory: Path) -> None:
        if self._np0 is not None:
            self._np0.save(directory)
            return
        records = (asdict(piece) for piece in self._pieces)
        data = b"".join(
            json_bytes({name: value for name, value in record.items() if name != "origin"}) + b"\n"
            for record in records
        )
        (directory / PIECES_FILE).write_bytes(data)
        if self._compactor is not None:
            state = self._compactor.state.record(publication=True)
            (directory / COMPACT_FILE).write_bytes(json_bytes(state) + b"\n")

    def restore(self, directory: Path) -> StateChange:
        if self._np0 is not None:
            return self._np0.restore(directory)
        data = (directory / PIECES_FILE).read_bytes()
        pieces = [SourcePiece(**parse_json(line)) for line in data.split(b"\n")[:-1]]
        index = BM25Index(pieces) if self._arm_module is rag else None
        if self._compactor is not None:
            state = parse_json((directory / COMPACT_FILE).read_bytes())
            self._compactor.state = ctx_compact.CompactState.read(state)
        self._pieces, self._index = pieces, index
        self._opened = {piece.root_id: piece for piece in self._pieces}
        return self._change()

    # --- 답 -------------------------------------------------------------------------

    def _over_limit(self, text: str) -> dict | None:
        """`text`를 넣고 답의 여유를 두면 served W를 넘는가. 넘으면 그 길이들이다."""
        tokens_in = self._backend.count_tokens(text)
        reserve = self._settings["answer_reserve_tokens"]
        window = self._backend.spec.served_w
        if tokens_in + reserve <= window:
            return None
        return {
            "reason": "context limit",
            "text_sha256": sha256_hex(text.encode()),
            "tokens_in": tokens_in,
            "reserve_tokens": reserve,
            "served_w": window,
        }

    def set_question_tier(self, tier: str) -> None:
        self._tier = tier

    def ask(self, question: Question, mode: str) -> Answer:
        if self._np0 is not None:
            return self._np0.ask(question, mode)
        diagnostic = None
        if self._diagnostic is not None:
            row = self._diagnostic.row(self._tier, question.item_id)
            diagnostic = row.live_parts({piece.root_id: piece.text for piece in self._pieces})
        context = None
        if diagnostic is not None:
            context = tuple(diagnostic)
        elif self._arm_module is rag:
            context = self._index.select(question.question)
        elif self._compactor is not None:
            visible = self._compactor.state.visible
            context = () if visible is None else (visible.part,)
        parts = request_parts(
            self._arm, self._pieces if context is None else context, question, mode,
            chat_template=self._chat_template,
        )
        answer = self._score_options(parts) if mode == "choice-pmi" else self._generate(parts)
        return answer if context is None else replace(answer, context=context)

    def _generate(self, parts: Mapping) -> Answer:
        prompt, limit = parts["prompt"], parts["max_new_tokens"]
        if over := self._over_limit(prompt):
            return Answer("", None, "unavailable", trace={"unavailable": over})
        first = self._backend.generate(prompt, max_new_tokens=limit).text
        final, retries, trace = first, (), None
        if needs_retry(first):
            again = render_retry(prompt, first)
            if over := self._over_limit(again):
                trace = {"retry_skipped": over}
            else:
                final = self._backend.generate(again, max_new_tokens=limit, retry_index=1).text
                retries = (final,)
        line = extract_answer_line(final)
        kind = "hold" if is_hold(line)[1] else "answer"
        return Answer(
            first, line if normalize(line) else None, kind, retry_texts=retries, trace=trace
        )

    def _score_options(self, parts: Mapping) -> Answer:
        if over := self._over_limit(parts["context"]):
            return Answer("", None, "unavailable", trace={"unavailable": over})
        conditional = self._backend.loglik(parts["context"], parts["continuations"])
        prior = self._backend.loglik(parts["prior_context"], parts["continuations"])
        scores = [
            {
                "option_index": index,
                "ll_cond_sum": given.ll_sum,
                "ll_prior_sum": alone.ll_sum,
                "n_tokens": given.n_tokens,
            }
            for index, (given, alone) in enumerate(zip(conditional, prior, strict=True))
        ]
        return Answer("", None, "answer", logprobs_by_option=scores)

    # --- 없는 능력 --------------------------------------------------------------------

    def fork_probe(self, questions: Sequence[Question], mode: str) -> Sequence[Answer]:
        return super().fork_probe(questions, mode)

    def sleep(self) -> StateChange:
        return super().sleep()

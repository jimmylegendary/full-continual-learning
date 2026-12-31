"""시험의 군: 투입하면서 실제로 학습하는 작은 군(PathGroup).

제품의 군이 아니다. runtime과 계약이 조각마다의 쓰기, Sleep, store의 이동을 진짜 backend에서 받는지를
보려고 둔 것이고, 답이 나아진다는 것을 보이지 않는다. 계약(`fcl.contracts`)만 쓴다.

- 모듈 하나(`MODULE`)에 rank 2의 변화량을 얹는다. A는 seed로 만들고 B는 0에서 시작한다. checkpoint를 받으면
  A는 그 파일의 bytes(float32, RANK×INPUTS)다. 그 파일도 시험이 만든 것이고 학습한 것이 아니다.
- 조각마다 그 글의 다음 token의 손실로 A와 B를 한 step 고친다.
- Sleep은 지금 가진 조각의 글 전부로 새 변화량을 두 step 학습해 앞의 것과 바꾼다. 조각이 없으면
  그대로다.
- store의 항목은 조각마다 하나이고, 그 step 뒤의 B의 사본이다. 내린 항목은 bytes만 갖는다.
- 복사본에 묻기는 변화량의 복사본을 얹고 묻는다. 묻고 나면 원래의 텐서를 다시 얹는다.
- 답은 질문의 틀로만 만든다. 조각의 글을 context에 넣지 않으므로 답에 닿는 것은 변화량뿐이다.

state digest가 덮는 것은 조각(다음 Sleep의 재료)과 A, B다. store의 항목은 답에 닿지 않아 넣지 않는다.
능력을 줄인 군이 필요하면 `capabilities`를 바꾼 하위 class를 만든다.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path

import torch

from fcl.contracts.adapter import (
    Answer,
    Capabilities,
    GroupAdapter,
    LowRankDelta,
    SourcePiece,
    StateChange,
    StateSize,
    digest_state,
)
from fcl.contracts.canon import sha256_hex
from fcl.contracts.errors import BAD_REQUEST, ContractError
from fcl.contracts.matching import extract_answer_line, is_hold, normalize
from fcl.contracts.prompt import ANSWER_CUE, render_prompt

MODULE = "model.layers.0.mlp.down_proj"
INPUTS, OUTPUTS = 64, 32  # 시험용 소형 모델에서 그 모듈의 크기
DELTA = "path"
RANK = 2
LEARNING_RATE = 0.1
MAX_NEW_TOKENS = 8
SLEEP_STEPS = 2


def _bytes(tensor: torch.Tensor) -> bytes:
    return tensor.detach().cpu().contiguous().numpy().tobytes()


def _tensor(data: bytes, shape: Sequence[int]) -> torch.Tensor:
    return torch.frombuffer(bytearray(data), dtype=torch.float32).reshape(tuple(shape)).clone()


class PathGroup(GroupAdapter):
    """조각마다 한 step 쓰고, Sleep에서 새 변화량으로 바꾸는 군."""

    def capabilities(self) -> Capabilities:
        return Capabilities(fork_probe=True, sleep=True, store=True, diff=True, reopen_feed=True)

    def open_session(self, spec, backend, meter):
        self._backend, self._meter = backend, meter
        self._seed = spec.seeds["init_seed"] or 0
        learned = None if spec.checkpoint is None else Path(spec.checkpoint).read_bytes()
        self._learned = learned and _tensor(learned, (RANK, INPUTS))
        self._reset()
        self._records = [{"kind": "arm", "arm": spec.arm}]

    def drain_records(self) -> Sequence[Mapping]:
        ready, self._records = self._records, []
        return ready

    def arm_manifest(self):
        return {
            "name": "path-test-group",
            "max_new_tokens": MAX_NEW_TOKENS,
            "module": MODULE,
            "rank": RANK,
            "learning_rate": LEARNING_RATE,
            "sleep_steps": SLEEP_STEPS,
        }

    # --- 변화량 ---------------------------------------------------------------------

    def _reset(self):
        """빈 state: 조각도 항목도 없고 변화량은 처음의 것이다."""
        self._pieces: list[SourcePiece] = []
        # 항목의 id → 올라와 있으면 텐서, 내려 있으면 그 bytes
        self._items: dict[str, torch.Tensor | bytes] = {}
        self._put(*self._fresh())

    def _fresh(self) -> tuple[torch.Tensor, torch.Tensor]:
        """처음의 A와 B. A는 checkpoint의 것이고, 없으면 seed로 만든다."""
        if self._learned is not None:
            return self._learned.clone(), torch.zeros(OUTPUTS, RANK)
        generator = torch.Generator().manual_seed(self._seed)
        a = torch.randn(RANK, INPUTS, generator=generator).mul(0.1)
        return a, torch.zeros(OUTPUTS, RANK)

    def _put(self, a: torch.Tensor, b: torch.Tensor):
        """A와 B를 얹는다. 이미 얹은 것이 있으면 바꾼다."""
        first = not hasattr(self, "_b")
        self._a, self._b = (part.requires_grad_(True) for part in (a, b))
        delta = LowRankDelta({MODULE: (self._a, self._b)})
        (self._backend.attach_delta if first else self._backend.replace_delta)(DELTA, delta)

    def _learn(self, text: str, call_kind: str):
        """다음 token의 손실로 A와 B를 한 step 고친다. autograd 블록 하나다."""
        ids = torch.tensor([self._backend.encode(text, template=False)])
        with self._backend.autograd(call_kind) as model:
            logits = model(input_ids=ids).logits[0, :-1]
            torch.nn.functional.cross_entropy(logits, ids[0, 1:]).backward()
        with torch.no_grad():
            for part in (self._a, self._b):
                part -= LEARNING_RATE * part.grad
                part.grad = None

    # --- 투입과 Sleep ---------------------------------------------------------------

    def _change(self) -> StateChange:
        layers = {"resident": 0, "lowered": 0, "archived": 0}
        for held in self._items.values():
            lowered = isinstance(held, bytes)
            layers["lowered" if lowered else "resident"] += len(held if lowered else _bytes(held))
        text = sum(len(piece.text.encode()) for piece in self._pieces)
        delta = len(_bytes(self._a)) + len(_bytes(self._b))
        return StateChange(
            StateSize(
                state_bytes=text + delta + sum(layers.values()),
                records=len(self._pieces),
                store_bytes=layers,
            )
        )

    def feed_piece(self, piece):
        with self._meter.tagged(case="accommodate", depth=1):
            self._learn(piece.text, "train")
        self._meter.write_step("train")
        self._pieces.append(piece)
        self._items[piece.root_id] = self._b.detach().clone()
        self._records.append({"kind": "piece", "id": piece.piece_id})
        return self._change()

    def end_feed(self):
        self._records.append({"kind": "feed-end"})
        return self._change()

    def retract_source(self, root_id, remaining):
        """남은 조각을 처음부터 다시 넣는다. 앞의 Sleep이 한 일도 없던 것이 된다."""
        self._reset()
        for piece in remaining:
            self.feed_piece(piece)
        return self._change()

    def replace_source(self, root_id, replacement, remaining):
        return self.retract_source(root_id, remaining)

    def sleep(self):
        if self._pieces:
            self._put(*self._fresh())
            text = "\n".join(piece.text for piece in self._pieces)
            for _ in range(SLEEP_STEPS):
                self._learn(text, "sleep")
            self._meter.write_step("sleep", steps=SLEEP_STEPS)
        self._records.append({"kind": "sleep"})
        return self._change()

    # --- store ----------------------------------------------------------------------

    def _shown(self, item_id: str) -> dict:
        lowered = isinstance(self._items[item_id], bytes)
        return {"item_id": item_id, "layer": "lowered" if lowered else "resident"}

    def store(self, action, item_id=None):
        if action == "ls":
            return [self._shown(name) for name in self._items], self._change()
        if item_id not in self._items:
            raise ContractError(BAD_REQUEST, "the store has no such item")
        held = self._items[item_id]
        if action != "show" and isinstance(held, bytes) is (action == "load"):
            source, target = "resident", "lowered"
            start = time.perf_counter_ns()
            if action == "load":
                source, target = target, source
                self._items[item_id] = _tensor(held, self._b.shape)
            else:
                self._items[item_id] = _bytes(held)
            self._meter.store_move(
                source=source, target=target, moved_bytes=4 * self._b.numel(),
                wall_ms=(time.perf_counter_ns() - start) / 1_000_000,
            )  # fmt: skip
            self._records.append({"kind": "store", "action": action, "id": item_id})
        return [self._shown(item_id)], self._change()

    # --- 답 -------------------------------------------------------------------------

    def ask(self, question, mode):
        self._records.append({"kind": "question", "id": question.item_id})
        options = None if mode == "gen" else question.options
        prompt = render_prompt("", question.question, options)
        plain = render_prompt("", question.question)
        counted = plain if mode == "choice-pmi" else prompt
        if self._backend.count_tokens(counted) + MAX_NEW_TOKENS > self._backend.spec.served_w:
            return Answer("", None, "unavailable", trace={"unavailable": {
                "text_sha256": sha256_hex(counted.encode()), "reserve_tokens": MAX_NEW_TOKENS,
            }})  # fmt: skip
        if mode == "choice-pmi":
            texts = [f" {option}" for option in question.options]
            given = self._backend.loglik(plain, texts)
            alone = self._backend.loglik(ANSWER_CUE, texts)
            return Answer("", None, "answer", logprobs_by_option=[
                {"option_index": index, "ll_cond_sum": one.ll_sum, "ll_prior_sum": other.ll_sum,
                 "n_tokens": one.n_tokens}
                for index, (one, other) in enumerate(zip(given, alone, strict=True))
            ])  # fmt: skip
        text = self._backend.generate(prompt, max_new_tokens=MAX_NEW_TOKENS).text
        line = extract_answer_line(text)
        kind = "hold" if is_hold(line)[1] else "answer"
        return Answer(text, line if normalize(line) else None, kind)

    def fork_probe(self, questions, mode):
        """변화량의 복사본을 얹고 묻는다. 끝나면(실패했어도) 원래의 것을 다시 얹는다."""
        kept = self._a, self._b
        self._put(*(part.detach().clone() for part in kept))
        try:
            return [self.ask(question, mode) for question in questions]
        finally:
            self._put(*kept)

    def diff(self) -> Mapping:
        return {"pieces": len(self._pieces), "items": len(self._items)}

    # --- digest, 저장, 복원 -----------------------------------------------------------

    def state_digest(self):
        delta = {
            name: {"shape": list(part.shape), "dtype": "float32", "data": _bytes(part)}
            for name, part in (("a", self._a), ("b", self._b))
        }
        return digest_state({"pieces": self._pieces, "delta": delta})

    def save(self, directory: Path):
        pieces = [asdict(piece) for piece in self._pieces]
        for record in pieces:
            del record["origin"]
        held = [self._shown(name) for name in self._items]
        (directory / "state.json").write_text(json.dumps({"pieces": pieces, "items": held}))
        parts = {"a": self._a, "b": self._b, **self._items}
        for name, part in parts.items():
            data = part if isinstance(part, bytes) else _bytes(part)
            (directory / f"{name}.bin").write_bytes(data)

    def restore(self, directory: Path):
        record = json.loads((directory / "state.json").read_text())
        self._pieces = [SourcePiece(**piece) for piece in record["pieces"]]
        a, b = self._a.shape, self._b.shape
        self._put(
            _tensor((directory / "a.bin").read_bytes(), a),
            _tensor((directory / "b.bin").read_bytes(), b),
        )
        self._items = {}
        for item in record["items"]:
            data = (directory / f"{item['item_id']}.bin").read_bytes()
            lowered = item["layer"] == "lowered"
            self._items[item["item_id"]] = data if lowered else _tensor(data, b)
        return self._change()


class SleeplessPathGroup(PathGroup):
    """Sleep의 능력만 표시하지 않은 군. 나머지는 위와 같다."""

    def capabilities(self) -> Capabilities:
        return Capabilities(fork_probe=True, store=True, diff=True, reopen_feed=True)

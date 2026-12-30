"""shard 하나의 일: 빈 가지의 일반 글, 대조(`base`와 `ctx`), 쓰기(k 하나).

`Runner`가 기반을 한 번 올려 여러 shard를 돈다. shard마다 `results/`에 다음을 쓴다(형식은
`common/rows.py`, `fcl/model/fast/store.py`. 읽는 쪽은 `judge/runs.py`다).

    function_check.json        함수 보존 점검. 다르면 INVALID다
    answers/<shard id>.jsonl   대조와 쓰기 shard의 답
    branches/<가지 id>/         쓰기 shard의 가지
    general_text.jsonl         일반 글의 NLL
    recall.jsonl               조각의 재현(조각 직후. 보정에는 없다). 쓰기 전은 쓰기의 첫 forward 값이다
    counts.json                계획, 한 것, 하지 않은 것(발산)의 수와 계수기

문서가 비워 둔 것과 여기서 정한 것:

- 시작한 쓰기 step은 「한 것」이다. 발산해 멈춘 step도 그렇다.
- 발산한 누적 가지 뒤의 snapshot은 만들지 않는다. 거기에 묻기로 한 질문의 행에는 만들었다면 가졌을
  가지 id를 적는다(이웃의 `wrong`도 같다).
- 「보조 생성의 비유한 수」는 그 가지로 실제로 낸 보조 생성에서 센다. `write`만이 아니라 이웃 질문의
  `wrong`도 든다.
- 보정 단계에서는 `write`의 본 판정 질문과 일반 글만 잰다. 조각의 재현과 텐서의 저장이 없다.
- 되풀이에서는 본 판정 질문만 네 조건으로 묻고 누적 가지를 만들지 않는다. 나머지(일반 글, 조각의 재현, 텐서의
  저장, 복원 검사, 발산의 처리)는 판정의 조각 직후와 같다.
- 보조 생성의 묶음 크기가 1이면 본 판정과 같은 함수(`generate_one`)로 낸다.
- 계획과 (한 것 + 하지 않은 것)이 다르면 INVALID다.
- 재는 쪽의 유한하지 않은 값도 INVALID다: 빈 가지의 일반 글 perplexity와, 대조의 본 판정 생성의 첫 답 자리
  logit. 조건과 까닭의 글은 판정의 순서 1과 같은 함수에서 나온다(`judge/rules.py`의 `empty_text_problem`,
  `judge/cell.py`의 `nonfinite_problems`). 물을 것을 모두 묻고 행을 쓴 뒤에 닫는다. 보조 생성과 쓴 가지의
  유한하지 않은 값은 결과이므로 닫지 않는다.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import torch

from experiments.p1.spk1.common import ids, lm, rows, shard
from experiments.p1.spk1.common.shard import Outcome, ShardInvalid
from experiments.p1.spk1.judge import rules
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.judge.cell import nonfinite_problems
from experiments.p1.spk1.judge.score import ASKED
from experiments.p1.spk1.runner import general_text, plan
from experiments.p1.spk1.runner.world import World
from experiments.p1.spk1.toy_world.files import json_bytes
from fcl.model.fast import store
from fcl.model.fast.attach import attach, full_logits, function_preservation
from fcl.model.fast.branch import BranchSpec, State, a0_sha256
from fcl.model.fast.write import WriteRecord, write_steps
from fcl.runtime import manifest as runtime

GENERATOR_VERSION = "toy1"
RESTORE_FORWARDS = 2  # 복원 검사의 logit 대조(가지마다)
_FROM_COUNTERS = {  # 세는 이름 -> (계수기의 종류들, 한 것의 자리)
    "generations": (("main", "aux"), "questions"),
    "general_text": (("general-text",), "forward_calls"),
    "function_check": (("function-check",), "forward_calls"),
    "restore_check": (("restore-check",), "forward_calls"),
    "reconstruction": (("reconstruction",), "forward_calls"),
}


class Body:
    """shard 하나를 도는 동안의 상태."""

    def __init__(self, runner: Runner, shard_id: str, results: Path) -> None:
        self.runner, self.shard_id, self.results = runner, shard_id, results
        self.shard = ids.parse_shard_id(shard_id)
        self.loaded = runner.loaded
        self.phase, self.skip = runner.phase, runner.skip
        self.world = runner.world(self.shard.world) if self.shard.world else None
        self.counters = lm.Counters()
        self.steps = Counter()  # done, skipped
        self.nonfinite = Counter()  # 대조의 조건 -> 첫 답 자리 logit이 유한하지 않은 본 판정 생성의 수
        self.answers: list[dict] = []
        self.texts: list[dict] = []
        self.recalls: list[dict] = []

    # --- 함께 쓰는 것 --------------------------------------------------------------

    def run(self) -> None:
        init_seed = 0 if self.world is None else self.world.init_seed
        with attach(self.loaded.model, BranchSpec(), init_seed=init_seed) as attachment:
            self.attachment, self.empty = attachment, attachment.state
            self.check_function()
            {"general-text": self.empty_text, "control": self.control, "write": self.write}[
                self.shard.kind
            ]()
        self.finish()
        if problems := self.measurement_problems():
            raise ShardInvalid("; ".join(problems))

    def tokens(self, piece: str) -> list[int]:
        return self.runner.encode(self.world.pieces[piece])

    def check_function(self) -> None:
        """빈 가지를 붙인 모델과 붙이지 않은 모델을 첫 조각(일반 글 shard는 첫 구간)으로 견준다."""
        if self.world is None:
            name, tokens = "general text window 0", self.runner.windows[0]
        else:
            name = self.world.originals[0]
            tokens = self.tokens(name)
        same, different = function_preservation(self.loaded.model, self.attachment, tokens)
        self.counters.add(self.phase, "function-check", forward_calls=2)
        record = {"passed": same, "different_elements": different, "input": name}
        rows.create_once(self.results / "function_check.json", json_bytes(record))
        if not same:
            raise ShardInvalid("함수 보존 점검이 실패했다")

    def ask(self, group: lm.QuestionGroup, questions: Sequence[str]) -> int:
        """한 질문 군을 묻는다. 첫 답 자리의 logit이 유한하지 않은 생성의 수를 준다."""
        items = [
            (q, self.runner.prompt(self.world.text(q, group.reading, group.condition)))
            for q in questions
        ]
        common = {
            "group": group,
            "stop_ids": self.loaded.stop_token_ids,
            "counters": self.counters,
            "phase": self.phase,
            "value_ids": self.runner.value_ids,
        }
        batch = 1 if group.is_main else self.runner.aux_batch
        if batch == 1:
            found = {
                q: lm.generate_one(self.loaded.model, prompt, question_id=q, **common)
                for q, prompt in items
            }
        else:
            pad = self.loaded.pad_token_id
            found = lm.generate_batch(
                self.loaded.model, items, batch_size=batch, pad_id=pad, **common
            )
        for question, one in found.items():
            self.answers.append(
                rows.answer_row(
                    question_id=question,
                    reading=group.reading,
                    condition=group.condition,
                    branch_id=group.branch_id,
                    output=lm.decode(self.loaded.tokenizer, one.token_ids),
                    output_token_ids=one.token_ids,
                    stop_reason=one.stop_reason,
                    first_logits_finite=one.first_logits_finite,
                    value_logprobs=one.value_logprobs,
                )
            )
        return sum(not one.first_logits_finite for one in found.values())

    def text(self, branch: str | None) -> None:
        """지금 끼운 가지의 일반 글."""
        for number, tokens in enumerate(self.runner.windows):
            total, count = lm.window_nll(
                self.loaded.model, tokens, counters=self.counters, phase=self.phase
            )
            self.texts.append(
                rows.general_text_row(branch_id=branch, window=number, nll_sum=total, tokens=count)
            )

    # --- 빈 가지 --------------------------------------------------------------------

    def empty_text(self) -> None:
        self.text(None)

    def control(self) -> None:
        """`base`와 `ctx`. `base`는 본문이 같은 질문에 한 번만 답한다."""
        answered: set[str] = set()
        for condition, places in plan.CONTROL_ORDER.items():
            for reading, kind in places:
                if not plan.asks(self.phase, (reading, kind), condition, self.skip):
                    continue
                questions = self.world.asked_everywhere(reading, kind)
                if condition == "base":
                    texts = {q: self.world.questions[q]["text"] for q in questions}
                    questions = [q for q in questions if texts[q] not in answered]
                    answered.update(texts.values())
                if questions:
                    group = lm.QuestionGroup(reading, condition, kind)
                    found = self.ask(group, questions)
                    self.nonfinite[condition] += found if group.is_main else 0

    def measurement_problems(self) -> list[str]:
        """재는 쪽의 유한하지 않은 값. 판정이 읽을 때 순서 1이 되는 것과 같은 조건이다."""
        if self.shard.kind == "general-text":
            problem = rules.empty_text_problem(self.texts)
            return [] if problem is None else [problem]
        if self.shard.kind == "control":
            return nonfinite_problems(self.world.id, self.nonfinite)
        return []

    # --- 쓰기 ----------------------------------------------------------------------

    def branch_id(self, context: str, reading: str) -> str:
        return ids.branch_id(
            context,
            self.shard.base,
            ids.SITE_DOWN_ALL_R8,
            ids.write_settings_hash(self.write_settings),
            self.shard.k,
            self.world.init_seed,
            reading,
        )

    def write(self) -> None:
        self.write_settings = self.runner.write_settings(self.shard)
        self.identity = self.runner.identity(self.results)
        for piece in self.world.originals:
            self.solo(piece)
        if self.phase == formats.JUDGEMENT:
            for context in self.world.contexts:
                self.cumulative(context)

    def groups(self, where: str, reading: str, branch: str):
        """이 가지에 묻는 질문 군들. `where`는 조각(조각 직후)이나 context(누적)다."""
        for (asked_in, kind), conditions in ASKED.items():
            for condition in ("write", "wrong"):
                if asked_in != reading or condition not in conditions:
                    continue
                if plan.asks(self.phase, (reading, kind), condition, self.skip):
                    owner = where if condition == "write" else self.world.neighbour(where)
                    yield (
                        lm.QuestionGroup(reading, condition, kind, branch),
                        self.world.asked(owner, reading, kind),
                    )

    def write_piece(self, state: State, piece: str) -> tuple[State, WriteRecord]:
        k = self.shard.k
        state, record = write_steps(
            self.loaded.model,
            self.attachment,
            state,
            self.tokens(piece),
            k,
            self.write_settings["eta"],
            clip_norm=self.write_settings["norm_clip"],
        )
        started = len(record.losses)
        self.steps.update(done=started, skipped=k - started)
        return state, record

    def evaluate(
        self, where: str, reading: str, branch: str, state: State | None, measured: bool
    ) -> int:
        """가지에 묻고 일반 글을 잰다. `state`가 None이면(발산) 하지 않은 것으로 적는다.

        유한하지 않은 보조 생성의 수를 준다.
        """
        if state is not None:
            self.attachment.use(state)
        nonfinite = 0
        for group, questions in self.groups(where, reading, branch):
            if state is not None:
                found = self.ask(group, questions)
                nonfinite += 0 if group.is_main else found
                continue
            self.counters.skip_diverged(self.phase, group.category, len(questions))
            self.answers += [
                rows.skipped_answer_row(
                    question_id=q, reading=reading, condition=group.condition, branch_id=branch
                )
                for q in questions
            ]
        if measured and state is not None:
            self.text(branch)
        elif measured:
            self.counters.skip_diverged(self.phase, "general-text", len(self.runner.windows))
        return nonfinite

    def solo(self, piece: str) -> None:
        """조각 하나를 빈 가지에 쓰고 묻는다."""
        context, number = ids.parse_piece_id(piece)
        branch = self.branch_id(context, f"solo-p{number}")
        state, record = self.write_piece(self.empty, piece)
        usable = None if record.diverged else state
        measured = piece in self.world.measured
        nonfinite = self.evaluate(piece, "solo", branch, usable, measured)
        kept = self.phase != formats.CALIBRATION
        if kept:
            self.recall(branch, piece, record, usable)
        self.save(branch, state, record, [piece], [], nonfinite, stored=kept and measured)

    def cumulative(self, context: str) -> None:
        """context의 조각들을 한 가지에 차례로 쓴다. 발산하면 그 snapshot까지만 만든다."""
        state, written, parents, diverged = self.empty, [], [], False
        for number, piece in enumerate(self.world.plan["context_pieces"][context], start=1):
            reading = f"v{number}"
            branch = self.branch_id(context, reading)
            if diverged:
                self.steps.update(skipped=self.shard.k)
                self.counters.skip_diverged(self.phase, "restore-check", RESTORE_FORWARDS)
                self.evaluate(context, reading, branch, None, reading == "v5")
                continue
            state, record = self.write_piece(state, piece)
            diverged = record.diverged
            written.append(piece)
            usable = None if diverged else state
            nonfinite = self.evaluate(context, reading, branch, usable, reading == "v5")
            self.save(branch, state, record, written, parents, nonfinite, stored=True)
            parents = [branch]

    def recall(self, branch: str, piece: str, record: WriteRecord, state: State | None) -> None:
        """조각의 재현. 쓰기 전은 쓰기의 첫 forward의 값이고, 쓴 뒤는 forward를 한 번 더 한다."""
        spans = self.runner.spans(self.world.pieces[piece])[1:]
        found = {"before": (record.losses[0], record.token_logprobs, record.token_top1)}
        if state is None:
            self.counters.skip_diverged(self.phase, "reconstruction", 1)
        else:
            tokens = self.tokens(piece)
            with torch.no_grad():
                logits = full_logits(self.loaded.model, tokens)[0, :-1].to(self.attachment.dtype)
                logprobs = torch.log_softmax(logits, dim=-1)
                target = torch.tensor(tokens[1:], device=logprobs.device)
                picked = logprobs.gather(1, target[:, None])[:, 0]
                top1 = logprobs.argmax(dim=-1) == target
            self.counters.add(self.phase, "reconstruction", forward_calls=1)
            found["after"] = (-float(picked.mean()), picked.tolist(), top1.tolist())
        for phase, (loss, logprobs, top1) in found.items():
            tokens = [
                {"start": start, "end": end, "logprob": logprob, "top1": first}
                for (start, end), logprob, first in zip(spans, logprobs, top1, strict=True)
            ]
            self.recalls.append(
                rows.recall_row(
                    branch_id=branch, piece_id=piece, phase=phase, loss=loss, tokens=tokens
                )
            )

    def save(
        self,
        branch: str,
        state: State,
        record: WriteRecord,
        pieces: Sequence[str],
        parents: Sequence[str],
        nonfinite: int,
        *,
        stored: bool,
    ) -> None:
        spec = self.attachment.spec
        meta = {
            **self.identity,
            "branch_id": branch,
            "site": spec.site,
            "rank": spec.rank,
            "k": self.shard.k,
            "write_settings": self.write_settings,
            "write_settings_sha256": ids.write_settings_hash(self.write_settings),
            "init_seed": self.world.init_seed,
            "a0_sha256": a0_sha256(self.empty),
            "source_root_ids": list(pieces),
            "parent_versions": list(parents),
            "losses": record.losses,
            "clip_ratios": record.clip_ratios,
            "diverged": record.diverged,
            "diverged_step": record.diverged_step,
            "aux_nonfinite_generations": nonfinite,
        }
        saved = store.save_branch(
            self.results / "branches" / branch,
            state,
            meta,
            store_tensors=stored,
            attachment=self.attachment,
            token_ids=self.tokens(pieces[0]),
        )
        if not stored:
            return
        if record.diverged:
            self.counters.skip_diverged(self.phase, "restore-check", RESTORE_FORWARDS)
        else:
            self.counters.add(self.phase, "restore-check", forward_calls=RESTORE_FORWARDS)
        if not saved["restore_check"]["passed"]:
            raise ShardInvalid(f"복원 검사가 실패했다: {ids.parse_branch_id(branch).reading}")

    # --- 끝 ------------------------------------------------------------------------

    def finish(self) -> None:
        for name, kind, found in (
            (f"answers/{self.shard_id}.jsonl", "answer", self.answers),
            ("general_text.jsonl", "general_text", self.texts),
            ("recall.jsonl", "recall", self.recalls),
        ):
            if found:
                (self.results / name).parent.mkdir(exist_ok=True)
                rows.write_rows(self.results / name, kind, found)
        record = self.counts()
        rows.create_once(self.results / "counts.json", json_bytes(record, indent=1))
        both = Counter(record["done"]) + Counter(record["not_done"])
        if both != Counter(record["planned"]):
            raise ShardInvalid(f"계획한 수와 다르다: {record['planned']} != {dict(both)}")

    def counts(self) -> dict:
        size = None if self.world is None else self.world.size
        planned = plan.shard_counts(self.shard_id, self.phase, skip=self.skip, size=size)
        counted = self.counters.record().get(self.phase, {})
        done = Counter(write_steps=self.steps["done"])
        not_done = Counter(write_steps=self.steps["skipped"])
        for name, (categories, field) in _FROM_COUNTERS.items():
            for category in categories:
                done[name] += counted.get(category, {}).get(field, 0)
                not_done[name] += counted.get(category, {}).get("skipped_diverged", 0)
        if "empty_general_text" in planned:  # 보정의 빈 가지는 표 밖이다
            done["empty_general_text"] = done.pop("general_text")
        return {
            "counts_as_evidence": self.runner.counts_as_evidence,
            "phase": self.phase,
            "planned": dict(planned),
            "done": {name: number for name, number in done.items() if number},
            "not_done": {name: number for name, number in not_done.items() if number},
            "not_run": list(plan.SKIP_ORDER[: self.skip]),
            "counters": counted,
        }


class Runner:
    """기반을 올려 shard들을 돈다. 기반이 바뀔 때만 다시 올린다."""

    def __init__(
        self,
        *,
        settings: str | Path,
        out: str | Path,
        worlds_dir: str | Path,
        general_text: str | Path,
        base_dirs: Mapping[str, str],
        skip: int = 0,
        opened: Callable[[], str | None] = lambda: None,
    ) -> None:
        self.settings = formats.load(settings)
        self.record = self.settings.record
        self.phase = self.record["phase"]
        self.counts_as_evidence = not self.record["rehearsal"]
        self.aux_batch = self.record["generation"]["auxiliary_batch"]
        self.out, self.worlds_dir, self.text_file = Path(out), Path(worlds_dir), general_text
        self.base_dirs, self.skip = base_dirs, skip
        self.opened = opened  # 그동안 열려고 한 「열면 안 되는 파일」의 이름을 주고 비운다
        self.base: str | None = None
        self.worlds: dict[str, World] = {}

    # --- 적재 ----------------------------------------------------------------------

    def load(self, base: str) -> None:
        if base == self.base:
            return
        formats.require_base(self.record, base)
        self.base = self.loaded = None  # 앞 기반을 먼저 놓는다
        registered = self.record["bases"][base]
        dtype = formats.MODEL_DTYPES[self.record["write_settings"]["dtype"]]
        device = "cpu" if self.record["gpu"] is None else "cuda"
        loaded = lm.load_base(self.base_dirs[base], dtype=dtype, device=device)
        found = {"files": loaded.files, "chat_template_sha256": loaded.chat_template_sha256}
        if any(found[name] != registered[name] for name in found):
            raise shard.ShardError(f"{base}: the loaded files are not those of the settings")
        self.base, self.loaded = base, loaded
        self.value_ids = lm.value_token_ids(loaded.tokenizer)
        windows = general_text.read(self.text_file, rehearsal=self.record["rehearsal"])
        self.windows = general_text.token_windows(windows, self.encode)

    def world(self, name: str) -> World:
        if name not in self.worlds:
            self.worlds[name] = World(self.worlds_dir / name)
        return self.worlds[name]

    # --- 글 ------------------------------------------------------------------------

    def encode(self, text: str) -> list[int]:
        """special token 없이 나눈 token."""
        return self.loaded.tokenizer(text, add_special_tokens=False).input_ids

    def spans(self, text: str) -> list[tuple[int, int]]:
        """token마다의 글자 구간."""
        found = self.loaded.tokenizer(
            text, add_special_tokens=False, return_offsets_mapping=True
        )
        return found.offset_mapping

    def prompt(self, text: str) -> list[int]:
        return lm.user_prompt_ids(self.loaded.tokenizer, text)

    # --- 기록 ----------------------------------------------------------------------

    def write_settings(self, one: ids.Shard) -> dict:
        eta = one.eta
        if eta is None:
            eta = float(self.record["eta"][one.base][str(one.k)])
        return ids.write_settings(**{**self.record["write_settings"], "eta": eta})

    def identity(self, results: Path) -> dict:
        """가지의 meta에 적는 기반과 코드."""
        config = json.loads((results / shard.CONFIG_NAME).read_bytes())
        return {
            "base_model_revision": config["model"]["revision"],
            "base_weights_sha256": {
                name: digest
                for name, digest in self.loaded.files.items()
                if name.endswith(".safetensors")
            },
            "code_sha256": config["code_sha256"],
            "code_commit": runtime.read_manifest(results.parent)["code"]["commit"],
        }

    def config(self, shard_id: str) -> dict:
        one, record = ids.parse_shard_id(shard_id), self.record
        registered, text = record["bases"][one.base], record["general_text"]["sha256"]
        config = {
            "settings_sha256": self.settings.sha256,
            "model": {
                "id": registered["model_id"],
                "revision": registered["revision"],
                "files": self.loaded.files,
                "tokenizer_sha256": self.loaded.tokenizer_sha256,
                "chat_template_sha256": self.loaded.chat_template_sha256,
                "dtype": self.loaded.dtype,
            },
            "world_sha256": text if one.world is None else record["worlds"][one.world],
            "generator_version": GENERATOR_VERSION,
            "served_context_w": self.loaded.context_window,
            "stop_token_ids": list(self.loaded.stop_token_ids),
            "question_batch": self.aux_batch,
            "criteria_sha256": record["documents"][formats.CRITERIA],
            "toy_world_spec_sha256": record["documents"][formats.SPEC],
            "value_token_ids": self.value_ids,
            "counts_as_evidence": self.counts_as_evidence,
            "phase": self.phase,
            "not_run": list(plan.SKIP_ORDER[: self.skip]),
        }
        if one.kind == "write":
            config["write_settings"] = self.write_settings(one)
            config["general_text_sha256"] = text
        return config

    # --- 실행 ----------------------------------------------------------------------

    def run(self, shard_id: str) -> Outcome:
        self.load(ids.parse_shard_id(shard_id).base)

        def body(results: Path) -> None:
            self.opened()  # 앞 shard의 것을 비운다
            Body(self, shard_id, results).run()
            if (name := self.opened()) is not None:
                raise ShardInvalid(f"모델을 돌리는 프로세스가 {name}을(를) 열려고 했다")

        os.makedirs(self.out, exist_ok=True)
        return shard.run_shard(self.out, shard_id, self.config(shard_id), body)

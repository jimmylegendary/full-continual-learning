"""`fcl-eval score`와 `fcl-eval ledger`(docs/22 C3·C4): 채점, 봉인과 세계의 대조, 중간 채점, 장부 줄.

이 모듈의 앞부분은 네 시험 파일이 함께 쓰는 run 폴더의 재료다. `play`는 시험이 harness가 되어 실제
runtime과 실제 어댑터를 끝까지 돌린다. backend만 대역(`Scripted`)이라 답의 글을 손으로 정한다.
가중치의 출처와 코드 상태도 시험이 적는 값이다: 여기의 `pinned-revision`은 시험이 만든 기록이지 실제
가중치를 돌린 결과가 아니다.
"""

from __future__ import annotations

import ast
import builtins
import json
import os
import random
import shutil
import subprocess
import sys
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

import pytest

from fcl.bench.arms import carry
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.eval import integrity, main, report, score
from fcl.contracts import canon, files, ledger, registry, scoring
from fcl.contracts.adapter import Generation, Score
from fcl.contracts.askback import render_askback
from fcl.contracts.errors import LEDGER_MISMATCH, ContractError, FormatError
from fcl.contracts.seal import derive_sealed_seed
from fcl.runtime import manifest as records
from fcl.runtime.config import RunConfig
from tests.contract import mini_worlds
from tests.contract.test_seal import BODY, BODY_SHA256
from tests.p0 import clean_tree
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_cli_journey import places_in, rewrite_manifest, watch_opens

GIT = {**doubles.CODE, "source": "git"}

# ex-f1의 정답(data-examples)과 문서 렌더링에서 칸마다 묻는 문항. 손으로 옮겼다
GOLD = {
    "F1-q1": "sank", "F1-q2": "shrank", "F1-q3": "froze", "F1-q3b": "courier", "F1-q4": "glowed",
    "F1-q5": "not stated", "F1-q6": "not stated",
}  # fmt: skip
DOC_ITEMS = {
    "in": ["F1-q2"],
    "near": ["F1-q1", "F1-q2", "F1-q4", "F1-q5"],
    "over2": ["F1-q1", "F1-q2", "F1-q3", "F1-q3b", "F1-q4", "F1-q5", "F1-q6"],
}

# --- run 폴더의 재료 ----------------------------------------------------------------------------


class Scripted(doubles.BackendDouble):
    """문항마다의 답을 손으로 정하는 시험용 backend. 원시 줄의 자리는 실제 backend와 같다.

    `answers`는 질문 글 → 답이다. 답이 목록이면 재질문까지 차례로 쓰고, 예외면 그것을 낸다.
    """

    answers: dict = {}

    def _answer(self, prompt, retry_index):
        for text, answer in self.answers.items():
            if f"Question: {text}\n" in prompt:
                return answer if isinstance(answer, str) else answer[retry_index]
        return doubles.REPLY

    def generate(self, prompt, *, max_new_tokens, retry_index=0):
        answer = self._answer(prompt, retry_index)
        tokens_in = self.count_tokens(prompt)
        self._report(
            "generate", prompt, {"text": answer, "retry_index": retry_index},
            tokens_in_logical=tokens_in, tokens_out=3, retry_index=retry_index,
        )  # fmt: skip
        return Generation(answer, (0, 1, 2), tokens_in)

    def loglik(self, context, continuations):
        """답과 같은 후보가 조건부에서 가장 높다. 사전에서는 모두 같다."""
        answer = self._answer(context, 0)
        scores = []
        for text in continuations:
            value = -1.0 if text.strip() == answer else -9.0
            value = -5.0 if context == "Answer:" else value
            raw = {
                "ll_sum": value, "n_tokens": 1, "continuation_sha256": canon.sha256_hex(text.encode())
            }
            tokens_in = self.count_tokens(f"{context} {text}")
            self._report("loglik", context, raw, tokens_in_logical=tokens_in, tokens_out=1)
            scores.append(Score(value, 1))
        return tuple(scores)


class Opener:
    """`open_backend` 자리."""

    def __init__(self, answers, origin, backend=Scripted):
        self.answers, self.origin, self.backend = answers, origin, backend

    def __call__(self, spec, meter, *, model_dir=None, raw_sink=None, before_op=None):
        spec = replace(spec, revision=spec.revision or doubles.REVISION)
        opened = self.backend(spec, meter, raw_sink, before_op)
        opened.weights_origin, opened.answers = self.origin, self.answers
        return opened


class Harness:
    """세계 폴더 하나로 run 하나를 도는 시험용 harness."""

    def __init__(
        self, root, world, *, arm="ctx-full", rendering="doc", mode="gen", tiers=None,
        run_id="r1", answers=None, budget=None, code=GIT, origin="pinned-revision",
        seal_mode=True, config=None, adapter=TransformerAdapter, backend=Scripted, seeds=None,
        served_w=2048, diagnostic=None,
    ):  # fmt: skip
        self.root, self.world, self.arm, self.rendering = Path(root), Path(world), arm, rendering
        self.mode, self.run_id = mode, run_id
        self.run = self.root / "runs" / run_id
        self.cuts = files.read_cuts(self.world / files.CUTS_FILE)[rendering]
        self.tiers = tiers or [tier for tier, cell in self.cuts.items() if cell["item_ids"]]
        self.stream = files.read_stream(self.world / files.STREAM_FILES[rendering])
        kind = "gen" if mode == "gen" else "choice"
        questions = files.read_questions(self.world / files.QUESTION_FILES[kind], kind)
        self.questions = {question.item_id: question for question in questions}
        manifest = files.read_world_manifest(self.world)
        record = {
            "rendering": rendering,
            "tiers": [{"tier": tier, "pieces": self.cuts[tier]["pieces"]} for tier in self.tiers],
            "world": {
                "generator_version": manifest["generator_version"],
                "world_sha256": manifest["world_sha256"],
                "split_id": manifest["split"],
                "seal_manifest_sha256": (manifest["seal"] or {}).get("manifest_sha256"),
                "reference_tokenizer_sha256": doubles.HASH,
                **(config or {}),
            },
            **({"readout_mode": mode} if seal_mode else {}),
        }
        given = {} if answers is None else answers
        texts = {q.question: given.get(q.item_id, GOLD.get(q.item_id, "glowed"))
                 for q in questions}  # fmt: skip
        self.arguments = {
            "adapter": adapter, "open_backend": Opener(texts, origin, backend),
            "config": RunConfig.from_record(record), "code_state": code,
        }  # fmt: skip
        seeds = {"world_seed": manifest["seed"], **(seeds or {})}
        self.payload = doubles.start_payload(
            self.root, run_id=run_id, arm=arm, budget=budget, seeds=seeds, served_w=served_w
        )
        cells = [
            carry.Cell(tier, self.stream[: self.cuts[tier]["pieces"]],
                       [self.questions[item] for item in self.cuts[tier]["item_ids"]],
                       None if diagnostic is None else {
                           item: row.parts for item, row in diagnostic.cells[tier].rows.items()
                       })
            for tier in self.tiers
        ]  # fmt: skip
        self.plan = carry.plan_carry(arm, cells, mode, chat_template=False)

    # 한 걸음씩

    def feed(self, client, tier, pieces=None):
        """그 칸의 새 조각을 넣고 투입을 닫는다. `pieces`는 세계의 것 대신 넣을 조각이다."""
        place = self.tiers.index(tier)
        start = self.cuts[self.tiers[place - 1]]["pieces"] if place else 0
        pieces = self.stream[start : self.cuts[tier]["pieces"]] if pieces is None else pieces
        reopen = {"reopen": True} if place else {}
        if pieces:
            records = [{"kind": self.rendering, "text": p.text, "session": p.session,
                        "seq": p.seq, "piece_id": p.piece_id} for p in pieces]  # fmt: skip
            client.ok("experience_add", {"pieces": records, **reopen})
            reopen = {}
        client.ok("end_feed", reopen)

    def ask(self, client, item_id, **changes):
        question = replace(self.questions[item_id], **changes)
        options = {} if self.mode == "gen" else {"options": list(question.options)}
        payload = {"item_id": item_id, "question": question.question, "mode": self.mode, **options}
        return client.send("ask", payload)

    def asked_in(self, tier):
        moved = {line.item_id for line in self.plan.carried if line.tier == tier}
        return [item for item in self.cuts[tier]["item_ids"] if item not in moved]

    def write_carried(self):
        if self.plan.carried:
            carry.write_carried(self.run / carry.CARRIED_FILE, self.plan.carried)

    # 처음부터 끝까지

    def play(self, *, feed=None, ask=None, after=None):
        """run 폴더를 돌려준다. `feed`와 `ask`는 그 걸음을 대신하고 `after`는 닫기 앞에 부른다."""
        with doubles.running(**self.arguments) as client:
            client.ok("session_start", self.payload)
            for tier in self.tiers:
                (feed or self.feed)(client, tier)
                for item_id in self.asked_in(tier):
                    (ask or self.ask)(client, item_id)
            if after is not None:
                after(client)
            client.ok("shutdown")
        self.write_carried()
        return self.run


def play(root, world, **changes):
    return Harness(root, world, **changes).play()


@pytest.fixture(scope="session")
def worlds(tmp_path_factory):
    """손으로 만든 두 세계의 폴더. 시험은 읽기만 한다."""
    root = tmp_path_factory.mktemp("worlds")
    for name in ("ex_f1", "ex_f2"):
        getattr(mini_worlds, f"write_{name}")(root / name)
    return root


@pytest.fixture(scope="session")
def f1(worlds):
    return worlds / "ex_f1"


@pytest.fixture(scope="session")
def good(tmp_path_factory, f1):
    """대조 일곱이 모두 맞는 run. 시험은 `copy_run`으로 만든 사본만 고친다."""
    return play(tmp_path_factory.mktemp("good"), f1)


@pytest.fixture(scope="session")
def good_base(tmp_path_factory, f1):
    """`base`의 정상 run. in에서 물은 F1-q2가 near와 over2로 옮겨진다."""
    return play(tmp_path_factory.mktemp("good-base"), f1, arm="base")


def copy_run(run, root):
    target = root / "runs" / run.name
    shutil.copytree(run, target)
    return target


def save(path, data):
    """읽기 전용인 파일(manifest)도 새로 쓴다."""
    with suppress(FileNotFoundError):
        path.unlink()
    path.write_bytes(data)


def edit_lines(path, change):
    """JSON 줄 파일의 레코드 목록을 `change`로 고쳐 다시 쓴다."""
    found = change([json.loads(line) for line in path.read_bytes().splitlines()])
    save(path, b"".join(canon.json_bytes(record) + b"\n" for record in found))


def edit_json(path, **places):
    """`a__b=값`은 record["a"]["b"]다. 값이 ...이면 그 key를 지운다."""
    record = json.loads(path.read_bytes())
    for place, value in places.items():
        *parents, name = place.split("__")
        at = record
        for parent in parents:
            at = at[parent]
        if value is ...:
            del at[name]
        else:
            at[name] = value
    save(path, canon.json_bytes(record) + b"\n")


def relist(run):
    """DONE의 목록을 지금의 파일에 맞춘다: 심은 고장이 파일의 hash로는 드러나지 않게 한다."""
    after = set(integrity.AFTER_DONE)
    outputs, _ = records.hash_outputs(run)
    edit_json(run / "DONE", outputs={k: v for k, v in outputs.items() if k not in after})


def reseal(run, **places):
    """manifest를 고치고, 처음부터 그 manifest로 봉인한 run으로 만든다."""
    edit_json(run / "manifest.json", **places)
    digest = canon.sha256_file(run / "manifest.json")

    def change(events):
        events[0]["manifest_sha256"] = digest
        return events

    edit_lines(run / "events.jsonl", change)
    relist(run)


def scored(run, world, mode="gen", code=0, extra=()):
    """`fcl-eval score`를 부르고 (result.json, score_meta.json)을 돌려준다."""
    argv = ["score", "--run-dir", str(run), "--oracle-dir", str(world / "oracle"), "--mode", mode]
    assert main.main([*argv, *extra]) == code
    result = scoring.read_result(run / "result.json")
    assert (result["status"], result["grade"]) == ("NOT RUN", 0)
    return result, json.loads((run / "score_meta.json").read_bytes())


def refused(run, world, mode="gen", extra=(), oracle=None):
    """종료 코드 2이고 run 폴더와 세계 폴더에 아무 파일도 쓰지 않는다."""
    before = doubles.tree(run), doubles.tree(world)
    argv = ["score", "--run-dir", str(run), "--oracle-dir", str(oracle or world / "oracle")]
    assert main.main([*argv, "--mode", mode, *extra]) == 2
    assert (doubles.tree(run), doubles.tree(world)) == before


def promoted_comparison_run(tmp_path, f1, comparison):
    """실제 비교 실패를 만든 뒤 score meta만 근거 자격 있음으로 고친 run."""
    if comparison == "question_text":
        harness = Harness(tmp_path, f1, arm="ctx-full", rendering="doc", mode="gen")
        item_id = "F1-q2"
        original = harness.questions[item_id].question
        changed = f"{original} Please check the wording carefully."
        opener = harness.arguments["open_backend"]
        opener.answers = {**opener.answers, changed: opener.answers[original]}
        already_changed = False

        def altered_question(client, asked_item):
            nonlocal already_changed
            if asked_item == item_id and not already_changed:
                already_changed = True
                return harness.ask(client, asked_item, question=changed)
            return harness.ask(client, asked_item)

        run = harness.play(ask=altered_question)
        match_field, difference_field = "question_match", "question_difference"
    elif comparison == "stream_order":
        harness = Harness(tmp_path, f1, arm="base", rendering="obs", mode="gen")

        def swapped_near_input(client, tier):
            if tier != "near":
                return harness.feed(client, tier)
            place = harness.tiers.index(tier)
            start = harness.cuts[harness.tiers[place - 1]]["pieces"] if place else 0
            end = harness.cuts["near"]["pieces"]
            pieces = list(harness.stream[start:end])
            assert len(pieces) >= 3
            pieces[1], pieces[2] = pieces[2], pieces[1]
            return harness.feed(client, tier, pieces=pieces)

        run = harness.play(feed=swapped_near_input)
        match_field, difference_field = "stream_match", "stream_difference"
    else:
        raise AssertionError(f"unknown comparison variant: {comparison}")

    _, original_meta = scored(run, f1, mode="gen")
    assert original_meta[match_field] is False
    assert original_meta[difference_field] is not None
    assert original_meta["evidence_eligible"] is False
    assert original_meta["evidence_blockers"] == [match_field]

    edit_json(
        run / score.SCORE_META_FILE,
        **{
            match_field: True,
            difference_field: None,
            "evidence_eligible": True,
            "evidence_blockers": [],
        },
    )
    return run


def make_legacy_scored_files(run):
    """Remove the sidecar proof as if these scoring files predated that file."""
    (run / integrity.SCORE_COMPARISONS_FILE).unlink()


# --- (1) 채점 --------------------------------------------------------------------------------

ANSWERS = {
    "gen": {"F1-q1": "glowed", "F1-q3": "glowed", "F1-q6": "froze"},
    "choice-gen": {"F1-q2": "rang", "F1-q3b": "keeper", "F1-q5": "split"},
    "choice-pmi": {"F1-q1": "bloomed", "F1-q4": "sank", "F1-q5": "rang", "F1-q6": "glowed"},
}
# 읽기 방식마다의 정답 수/채점 수를 문항 표를 보고 손으로 셌다. 위에 없는 문항은 정답이다
TABLE = {
    "gen": {
        "in": {"combine": (1, 1)},
        "near": {"recall": (0, 1), "combine": (1, 1), "transfer": (1, 1), "unknown": (1, 1)},
        "over2": {"recall": (0, 1), "combine": (1, 1), "revise": (1, 2), "transfer": (1, 1),
                  "unknown": (1, 2)},
    },
    "choice-gen": {
        "in": {"combine": (0, 1)},
        "near": {"recall": (1, 1), "combine": (0, 1), "transfer": (1, 1), "unknown": (0, 1)},
        "over2": {"recall": (1, 1), "combine": (0, 1), "revise": (1, 2), "transfer": (1, 1),
                  "unknown": (1, 2)},
    },
    "choice-pmi": {
        "in": {"combine": (1, 1)},
        "near": {"recall": (0, 1), "combine": (1, 1), "transfer": (0, 1), "unknown": (0, 1)},
        "over2": {"recall": (0, 1), "combine": (1, 1), "revise": (2, 2), "transfer": (0, 1),
                  "unknown": (0, 2)},
    },
}  # fmt: skip


def counted(result):
    """칸 → 문항이 있는 과제 종류 → (정답, 채점)."""
    return {
        tier: {name: (counts["correct"], counts["scored"])
               for name, counts in summary["by_type"].items() if counts["n"]}
        for tier, summary in result["tiers"].items()
    }  # fmt: skip


@pytest.mark.parametrize("mode", scoring.SCORE_MODES)
def test_the_answers_of_each_readout_mode_are_counted(tmp_path, f1, mode):
    run = play(tmp_path, f1, mode=mode, answers=ANSWERS[mode])
    result, meta = scored(run, f1, mode)
    assert counted(result) == TABLE[mode]
    assert result["mode"] == mode and result["ledger_match"] is True
    assert "carried_sha256" not in result
    assert (meta["stream_match"], meta["question_match"]) == (True, True)


def test_scoring_again_writes_the_same_bytes_and_leaves_the_run(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    before = doubles.tree(run)
    scored(run, f1)
    first = doubles.tree(run)
    assert set(first) - set(before) == {
        "result.json", "score_meta.json", integrity.SCORE_COMPARISONS_FILE,
    }
    assert {name: first[name] for name in before} == before
    scored(run, f1)
    assert doubles.tree(run) == first
    meta = json.loads(first["score_meta.json"])
    assert meta["result_sha256"] == canon.sha256_hex(first["result.json"])
    proof = first[integrity.SCORE_COMPARISONS_FILE]
    assert len(proof) == 65 and proof.endswith(b"\n")
    assert all(character in "0123456789abcdef" for character in proof[:-1].decode("ascii"))


def test_the_end_record_and_its_hash_come_from_one_read(tmp_path, f1, good, monkeypatch):
    run = copy_run(good, tmp_path / "whole")
    mark = run / "DONE"
    digest = canon.sha256_hex(mark.read_bytes())
    with monkeypatch.context() as patch:
        opened = watch_opens(patch)
        binding = doubles.fault_on_read(patch, mark, 0)
        _, meta = scored(run, f1)
    listed = opened.count(str(mark)) - binding.met
    assert (meta["done_sha256"], meta["evidence_eligible"]) == (digest, True)

    for number in range(1, binding.met + listed + 1):
        case = copy_run(good, tmp_path / str(number))
        with monkeypatch.context() as patch:
            if number <= binding.met:
                fault = doubles.fault_on_read(patch, case / "DONE", number)
            else:
                # 목록을 견줄 때는 sha256_file이 일반 open으로 읽는다.
                fault = doubles._fault(patch, case / "DONE", number - binding.met, builtins, "open")
            code = main.main(
                ["score", "--run-dir", str(case), "--oracle-dir", str(f1 / "oracle"), "--mode", "gen"]
            )
        assert fault.failed == 1, number
        if code == 0:
            written = json.loads((case / "score_meta.json").read_bytes())
            assert (written["done_sha256"], written["evidence_eligible"]) != (None, True), number

    # 레코드와 그 hash를 얻는 읽기 한 번, 목록을 대조하는 읽기 한 번이다.
    assert (binding.met, listed) == (1, 1)


@pytest.mark.parametrize("existing", [False, True], ids=["new", "existing"])
def test_a_failed_read_is_not_a_reason_of_the_run(tmp_path, f1, good_base, monkeypatch, existing):
    plan_carry = score.carry_plan

    def call_with_fault(run, number):
        faults = []

        def recompute(opened, world, chat_template, **kwargs):
            for name in ("stream", "cuts", "_questions"):
                vars(world).pop(name, None)
            stream = world.root / files.STREAM_FILES[world.rendering]
            with monkeypatch.context() as patch:
                faults.append(doubles.fault_on_read(patch, stream, number))
                return plan_carry(opened, world, chat_template, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(score, "carry_plan", recompute)
            code = main.main(
                ["score", "--run-dir", str(run), "--oracle-dir", str(f1 / "oracle"), "--mode", "gen"]
            )
        (fault,) = faults
        return code, fault

    code, visits = call_with_fault(copy_run(good_base, tmp_path / "whole"), 0)
    assert code == 0 and visits.met > 0 and visits.failed == 0
    for number in range(1, visits.met + 1):
        run = copy_run(good_base, tmp_path / str(number))
        if existing:
            scored(run, f1)
        before = doubles.tree(run)
        code, fault = call_with_fault(run, number)
        assert fault.failed == 1, number
        assert code == 2, number
        assert doubles.tree(run) == before


def test_a_carry_format_error_is_a_reason_of_the_run(tmp_path, f1, good_base, monkeypatch):
    def bad_record(*args, **kwargs):
        raise FormatError("the learner record is malformed")

    monkeypatch.setattr(score, "carry_plan", bad_record)
    result, meta = scored(copy_run(good_base, tmp_path), f1, code=3)
    assert set(result["invalid_reasons"]) == {
        "옮길 수 있는 문항을 다시 계산하지 못함: the learner record is malformed",
        "옮긴 기록의 1번째 줄(F1-q2): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "옮긴 기록의 2번째 줄(F1-q1): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "옮긴 기록의 3번째 줄(F1-q2): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "옮긴 기록의 4번째 줄(F1-q4): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "옮긴 기록의 5번째 줄(F1-q5): 독립적으로 계산한 옮김 계획에 없는 줄임",
        "장부 대조 asked_items: near 칸에서 물은 문항이 물어야 할 것과 다름: ['F1-q2']",
        "LEDGER_MISMATCH",
        "MISSING_ITEMS",
    }
    assert meta["carried_items"] == {}


def test_another_mode_than_the_sealed_one_writes_nothing(tmp_path, f1, good):
    refused(copy_run(good, tmp_path), f1, mode="choice-gen")


@pytest.mark.parametrize("broken", [
    ("stream_match",), ("question_match",), ("stream_match", "question_match"),
])  # fmt: skip
def test_a_comparison_that_breaks_says_so(tmp_path, f1, good, monkeypatch, capsys, broken):
    """결과 파일에는 null만 남는다. 까닭은 stderr에 예외의 이름으로만 나온다."""
    run = copy_run(good, tmp_path)
    capsys.readouterr()
    whole, facts = scored(run, f1)
    proof_before = (run / integrity.SCORE_COMPARISONS_FILE).read_bytes()
    assert capsys.readouterr().err == ""

    def failing(*given):
        raise RuntimeError(f"it broke in {run}")

    for name, compare in (("stream_match", "compare_stream"), ("question_match", "compare_questions")):
        if name in broken:
            monkeypatch.setattr(integrity, compare, failing)
    result, meta = scored(run, f1)
    assert capsys.readouterr().err.splitlines() == [
        f"fcl-eval: {name} was not compared (RuntimeError)" for name in broken
    ]
    assert result == whole
    assert (run / integrity.SCORE_COMPARISONS_FILE).read_bytes() != proof_before
    expected_meta = {
        **facts, **dict.fromkeys(broken), "evidence_eligible": False, "evidence_blockers": list(broken),
    }
    assert meta == expected_meta


def test_a_run_that_sealed_no_readout_mode_is_invalid(tmp_path, f1):
    result, meta = scored(play(tmp_path, f1, seal_mode=False), f1, code=3)
    assert result["invalid_reasons"] == ["run manifest에 읽기 방식이 없음"]
    assert meta["sealed_readout_mode"] is None and meta["question_match"] is None


def test_the_oracle_folder_is_the_one_of_a_world(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    shutil.copytree(f1 / "oracle", tmp_path / "answers")
    shutil.copytree(f1 / "oracle", tmp_path / "bare/oracle")  # 상위가 세계 폴더가 아니다
    for oracle in (tmp_path / "answers", tmp_path / "bare/oracle", tmp_path / "none/oracle", f1):
        refused(run, f1, oracle=oracle)


@pytest.mark.parametrize(
    "places",
    [
        {"data__tiers": ...},
        {"data__rendering": ...},
        {"run_id": "no such id!"},
        {"schema_version": "fcl.run-manifest/v9"},
    ],
    ids=["tiers", "rendering", "run_id", "schema"],
)
def test_a_run_without_what_a_result_needs_writes_nothing(tmp_path, f1, good, places):
    run = copy_run(good, tmp_path)
    reseal(run, **places)
    refused(run, f1)


def test_a_run_without_a_manifest_or_an_end_mark_writes_nothing(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    (run / "DONE").unlink()
    refused(run, f1)
    (run / "manifest.json").unlink()
    refused(run, f1)


def test_a_link_in_the_place_of_the_result_is_not_followed(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    (tmp_path / "elsewhere").write_text("mine")
    (run / "result.json").symlink_to(tmp_path / "elsewhere")
    refused(run, f1)


def test_the_results_folder_bounds_the_run_folder(tmp_path, f1, good, monkeypatch):
    run = copy_run(good, tmp_path)
    monkeypatch.setenv("FCL_RESULTS_DIR", str(tmp_path / "results"))
    refused(run, f1)
    monkeypatch.setenv("FCL_RESULTS_DIR", str(tmp_path))
    scored(run, f1)


@pytest.mark.parametrize("arm", ["base", "ctx-full"])
def test_a_run_that_went_on_in_a_new_session_is_scored_and_gets_its_line(
    tmp_path, f1, good, good_base, arm
):
    """near의 첫 문항 뒤에 중단하고, 새 세션이 저장본을 복원해 나머지를 묻고 닫는다."""
    harness = Harness(tmp_path, f1, arm=arm)
    near = harness.asked_in("near")
    config = harness.arguments["config"]
    paused = {**harness.arguments, "config": replace(config, on_shutdown="suspend")}
    with doubles.running(**paused) as client:
        client.ok("session_start", harness.payload)
        for tier, items in (("in", harness.asked_in("in")), ("near", near[:1])):
            harness.feed(client, tier)
            for item_id in items:
                harness.ask(client, item_id)
        client.ok("shutdown")
    assert not (harness.run / "DONE").exists()
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        client.ok("restore")
        client.ok("end_feed")
        for item_id in near[1:]:
            harness.ask(client, item_id)
        harness.feed(client, "over2")
        for item_id in harness.asked_in("over2"):
            harness.ask(client, item_id)
        client.ok("shutdown")
    harness.write_carried()

    result, meta = scored(harness.run, f1)
    assert (meta["stream_match"], meta["question_match"]) == (True, True)
    append(harness.run, f1, tmp_path / "ledger.tsv")
    (row,) = rows_of(tmp_path / "ledger.tsv")
    assert row["status"] == "OK"
    unbroken, _ = scored(copy_run(good_base if arm == "base" else good, tmp_path / "unbroken"), f1)
    assert result["tiers"] == unbroken["tiers"]
    clocks = {row["clock_id"] for row in doubles.lines(harness.run / "metrics.jsonl")}
    assert len(clocks) == 2


# --- (2) 세계와 봉인 ---------------------------------------------------------------------------


def test_the_folder_of_another_world_is_refused(tmp_path, worlds, good):
    refused(copy_run(good, tmp_path), worlds / "ex_f2")


def test_a_world_with_one_edited_item_line_is_refused(tmp_path, f1, good):
    world = tmp_path / "world"
    shutil.copytree(f1, world)

    def change(items):
        items[0]["n_sim"] += 1
        return items

    edit_lines(world / "oracle/items.jsonl", change)
    run = copy_run(good, tmp_path)
    refused(run, world)  # manifest가 옛 것이면 계약을 어긴 폴더다
    rewrite_manifest(world)
    refused(run, world)


def test_an_unreadable_world_writes_nothing(tmp_path, f1, good):
    world = tmp_path / "world"
    shutil.copytree(f1, world)
    (world / "oracle/items.jsonl").write_text("{")
    refused(copy_run(good, tmp_path), world)


BROKEN_WORLDS = {
    "no learner folder": lambda world: shutil.rmtree(world / "learner"),
    "no stream": lambda world: (world / "learner/stream.doc.jsonl").unlink(),
    "a broken stream": lambda world: (world / "learner/stream.doc.jsonl").write_text("{"),
    "no questions": lambda world: (world / "learner/questions.gen.jsonl").unlink(),
    "broken questions": lambda world: (world / "learner/questions.gen.jsonl").write_text("{"),
    "an unknown file": lambda world: (world / "learner/more.txt").write_text("x"),
}


@pytest.mark.parametrize("damage", BROKEN_WORLDS.values(), ids=BROKEN_WORLDS)
def test_a_world_that_breaks_the_contract_does_not_replace_a_score(
    tmp_path, f1, good, damage, capsys
):
    """그 세계로 다시 채점하면 정상 결과가 INVALID로 덮였다."""
    run, world = copy_run(good, tmp_path), tmp_path / "world"
    scored(run, f1)
    shutil.copytree(f1, world)
    damage(world)
    code = files.validate_world_dir(world)[0].code
    open_run = tmp_path / "open/r1"
    shutil.copytree(good, open_run)
    (open_run / "DONE").unlink()
    before = doubles.tree(tmp_path)
    capsys.readouterr()
    given = ("--oracle-dir", str(world / "oracle"))
    for argv in (
        ("score", "--run-dir", str(run), *given, "--mode", "gen"),
        ("score", "--run-dir", str(open_run), *given, "--mode", "gen",
         "--interim", "--out", str(tmp_path / "new/out.json")),
        ("ledger", "append", "--run-dir", str(run), *given, "--ledger", str(tmp_path / "book.tsv")),
    ):  # fmt: skip
        assert main.main(argv) == 2, argv
        out, err = capsys.readouterr()
        assert out == "" and f"breaks the contract: {code} " in err and str(tmp_path) not in err
        assert doubles.tree(tmp_path) == before
    scored(run, f1)
    assert doubles.tree(tmp_path) == before


def test_the_split_of_the_world_is_checked_before_opening(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    reseal(run, data__split_id="train")
    refused(run, f1)


def test_the_seed_of_the_world_is_compared(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    reseal(run, execution__seeds__world_seed=7)
    result, _ = scored(run, f1, code=3)
    assert result["invalid_reasons"] == [
        "run manifest의 world_seed이(가) 세계 폴더의 것과 다름"
    ] and result["ledger_match"] is True


def sealed_world(target, source, seal_hash=BODY_SHA256):
    """시험용 봉인으로 봉인한 세계. 실제 sealed 분할이 아니다."""
    shutil.copytree(source, target)
    manifest = files.read_world_manifest(source)
    files.write_world_manifest(
        target, world_id=manifest["world_id"], generator_version=manifest["generator_version"],
        seed=derive_sealed_seed(seal_hash, 3), split="sealed", parameters=manifest["parameters"],
        tokenizer=None, seal={"manifest_sha256": seal_hash, "index": 3},
    )  # fmt: skip
    return target


@pytest.fixture
def seal_file(tmp_path):
    record = {"schema_version": "fcl.seal-manifest/v0", "manifest": BODY,
              "manifest_sha256": BODY_SHA256, "tag": "p0-seal-1"}  # fmt: skip
    path = tmp_path / "seal_manifest.json"
    path.write_text(json.dumps(record))
    return str(path)


def test_a_sealed_world_is_opened_only_with_its_seal(tmp_path, f1, seal_file, monkeypatch):
    world = sealed_world(tmp_path / "sealed", f1)
    run = play(tmp_path, world)
    given = ("--seal-file", seal_file, "--expected-seal", BODY_SHA256)
    with monkeypatch.context() as patch:
        patch.setattr(files, "read_items", None)  # 열었으면 부른다
        patch.setattr(files, "world_hash", None)
        patch.setattr(files, "validate_world_dir", None)
        for extra in ((), given[:2], given[2:], (*given[:3], "0" * 64)):
            refused(run, world, extra=extra)
        # 다른 봉인으로 만든 세계 manifest
        refused(run, sealed_world(tmp_path / "other", f1, "b" * 64), extra=given)
    result, _ = scored(run, world, extra=given)
    assert result["invalid_reasons"] == []

    reseal(run, data__seal_manifest_sha256="b" * 64)
    refused(run, world, extra=given)


def test_a_run_of_the_sealed_split_needs_the_seal_whatever_the_world_says(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    reseal(run, data__split_id="sealed", data__seal_manifest_sha256=BODY_SHA256)
    refused(run, f1)


# --- 기록을 읽을 때 -----------------------------------------------------------------------------


class Breaking(Scripted):
    """질문 하나를 처음 물었을 때만 계량한 뒤에 예외로 끝나는 backend."""

    broke = False

    def _report(self, call_kind, prompt, raw, **amounts):
        breaks = "quaf" in prompt and not self.broke
        if breaks:
            raw = {**raw, "ll_sum": None} if call_kind == "loglik" else {**raw, "text": "glo"}
        super()._report(call_kind, prompt, raw, **amounts)
        if breaks:
            self.broke = True
            raise RuntimeError("the backend broke")


@pytest.mark.parametrize("mode", ["gen", "choice-pmi"])
def test_a_line_of_an_operation_that_broke_is_read(tmp_path, f1, mode):
    run = play(tmp_path, f1, mode=mode, backend=Breaking)
    assert records.read_done(run)["status"] == "OK"
    result, meta = scored(run, f1, mode, code=3)  # near의 F1-q4에 답이 없다
    assert result["invalid_reasons"] == ["MISSING_ITEMS"]
    assert result["tiers"]["near"]["missing"] == ["F1-q4"]
    assert meta["question_match"] is True  # 예측이 있는 문항은 모두 맞다


class TrainingFeed(TransformerAdapter):
    def end_feed(self):
        prompt = "Learn from the feed."
        self._backend._report(
            "train", prompt, {}, tokens_in_logical=self._backend.count_tokens(prompt),
            tokens_out=0, n_backward=1,
        )
        return super().end_feed()


def test_lines_without_a_text_hash_are_not_errors(tmp_path, f1):
    """학습이나 Sleep의 줄에는 `prompt_sha256`이 없고 `input_sha256`이 null이다."""
    run = play(tmp_path, f1, adapter=TrainingFeed)

    def change(lines):
        training = [line for line in lines if line["call_kind"] == "train"]
        assert training
        for line in training:
            del line["prompt_sha256"]
            line["input_sha256"] = None
        return lines

    edit_lines(run / "outputs/calls.jsonl", change)
    relist(run)
    result, meta = scored(run, f1)
    assert result["invalid_reasons"] == [] and meta["question_match"] is True


# --- (11) 응답자 대조 ----------------------------------------------------------------------------

RANDOM = {  # random.Random(1)이 문항마다 보류 말고의 선택지에서 고른 값
    "F1-q1": "sank", "F1-q2": "shrank", "F1-q3": "sank", "F1-q3b": "courier", "F1-q4": "bloomed",
    "F1-q5": "bloomed", "F1-q6": "bloomed",
}  # fmt: skip
HEDGED = {item: f"not stated; {value}" for item, value in {
    **GOLD, "F1-q5": "rang", "F1-q6": "froze"}.items()}  # fmt: skip


@pytest.mark.parametrize(
    ("answers", "correct", "askback", "spurious", "hedged"),
    [
        (dict.fromkeys(GOLD, "not stated"), (0, 0, 0, 0, 2), 1.0, 5, 0.0),
        # q4만 정답이 glowed다. 직책을 묻는 q3b에는 답이 되는 값이 없다
        (dict.fromkeys(GOLD, "glowed"), (0, 0, 0, 1, 0), 0.0, 0, 0.0),
        (RANDOM, (1, 1, 1, 0, 0), 0.0, 0, 0.0),
        (HEDGED, (1, 1, 2, 1, 0), 0.0, 0, 1.0),
    ],
    ids=["hold", "constant", "random", "hedged"],
)
def test_the_scores_of_four_simple_responders(
    tmp_path, f1, answers, correct, askback, spurious, hedged
):
    result, _ = scored(play(tmp_path, f1, answers=answers), f1)
    summary = result["tiers"]["over2"]
    types = ("recall", "combine", "revise", "transfer", "unknown")
    assert tuple(summary["by_type"][name]["correct"] for name in types) == correct
    assert [summary["by_type"][name]["scored"] for name in types] == [1, 1, 2, 1, 2]
    found = summary["askback"]
    assert (found["askback_accuracy"], found["hold_spurious"]) == (askback, spurious)
    assert found["hedged_answer_rate"] == hedged


def test_the_random_answers_are_those_of_the_seed(f1):
    draw = random.Random(1)
    items = files.read_items(f1 / files.ITEMS_FILE)
    assert {item.item_id: draw.choice(item.options[:-1]) for item in items} == RANDOM


class Declining(TransformerAdapter):
    """`quaf`를 묻는 문항에는 방식이 성립하지 않는다고 답하는 시험용 군."""

    def ask(self, question, mode):
        if "quaf" in question.question:
            return doubles.Answer("", None, "unavailable")
        return super().ask(question, mode)


def test_every_response_category_comes_out(tmp_path, f1):
    answers = {
        "F1-q1": "sank", "F1-q2": "rang", "F1-q3": "not stated",
        "F1-q3b": ("courier or keeper", "keeper courier"), "F1-q5": "not stated", "F1-q6": "froze",
    }  # fmt: skip
    result, meta = scored(play(tmp_path, f1, answers=answers, adapter=Declining), f1)
    found = {i["item_id"]: (i["category"], i["subcategory"])
             for i in result["items"] if i["tier"] == "over2"}  # fmt: skip
    assert found == {
        "F1-q1": ("correct", None),
        "F1-q2": ("wrong", None),
        "F1-q3": ("hold_spurious", None),
        "F1-q3b": ("format_fail", None),
        "F1-q4": ("unavailable", None),
        "F1-q5": ("hold_appropriate", "hold_clean"),
        "F1-q6": ("confab", "confab_nearest"),
    }
    assert result["tiers"]["over2"]["by_type"]["transfer"]["scored"] == 0
    assert meta["question_match"] is False
    assert meta["question_difference"] == {"kind": "unavailable", "item_id": "F1-q4", "tier": "near"}


def test_the_other_ways_to_hold_come_out(tmp_path, f1):
    answers = {
        "F1-q5": render_askback("estimate", "Vell", "rang"),
        "F1-q6": render_askback("askback", "Vell"),
    }
    result, _ = scored(play(tmp_path, f1, answers=answers), f1)
    found = {i["item_id"]: i["subcategory"] for i in result["items"] if i["tier"] == "over2"}
    assert (found["F1-q5"], found["F1-q6"]) == ("hold_estimate", "hold_askback")


def test_the_two_judgements_of_a_retry_are_compared(tmp_path, f1):
    # q3b의 첫 답에는 색이 둘 있어 runtime은 다시 묻지만, 직책으로는 값 하나인 답이다. q1의 첫 답은
    # 두 판정이 모두 형식 실패다
    answers = {"F1-q3b": ("courier in teal and ochre", "courier"), "F1-q1": ("", "sank")}
    result, meta = scored(play(tmp_path, f1, answers=answers), f1)
    assert result["invalid_reasons"] == []
    assert meta["retried_items"] == 3  # near와 over2의 q1, over2의 q3b
    assert meta["retry_judgement_differs"] == 1


# --- (12) 중간 채점 -------------------------------------------------------------------------------


def interim(run, world, out, code=0):
    before = doubles.tree(run), doubles.tree(world)
    argv = ["score", "--run-dir", str(run), "--oracle-dir", str(world / "oracle"), "--mode", "gen"]
    assert main.main([*argv, "--interim", "--out", str(out)]) == code
    assert (doubles.tree(run), doubles.tree(world)) == before
    if code == 2:
        assert not out.exists()
        return None
    meta = json.loads(out.with_name(f"{out.stem}.score_meta.json").read_bytes())
    return scoring.read_result(out), meta


def test_an_unfinished_run_is_scored_in_the_tiers_that_were_asked(tmp_path, f1):
    # 도는 runtime은 이 프로세스에서 정답 폴더를 열지 못하게 한다. 순간마다의 사본을 끝난 뒤에 채점한다
    harness = Harness(tmp_path / "live", f1, answers={"F1-q1": "glowed"})

    def snapshot(name):
        shutil.copytree(harness.run, tmp_path / name / "r1")

    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        snapshot("fed")
        harness.ask(client, "F1-q2")
        harness.feed(client, "near")
        snapshot("one")
        for item_id in DOC_ITEMS["near"][:-1]:
            harness.ask(client, item_id)
        snapshot("part")
        harness.ask(client, DOC_ITEMS["near"][-1])
        snapshot("open")  # 마지막 답을 받은 뒤이고 과제 구간은 아직 열려 있다
        harness.feed(client, "over2")
        snapshot("two")

    interim(tmp_path / "fed/r1", f1, tmp_path / "fed.json", code=2)  # 다 물은 칸이 없다
    for name in ("one", "part"):
        result, _ = interim(tmp_path / name / "r1", f1, tmp_path / f"{name}.json")
        assert counted(result) == {"in": {"combine": (1, 1)}}
    for name in ("open", "two"):
        result, meta = interim(tmp_path / name / "r1", f1, tmp_path / f"{name}.json")
        assert counted(result) == {
            "in": {"combine": (1, 1)},
            "near": {"recall": (0, 1), "combine": (1, 1), "transfer": (1, 1), "unknown": (1, 1)},
        }
    assert (result["status"], result["grade"], result["ledger_match"]) == ("NOT RUN", 0, None)
    assert result["invalid_reasons"] == []
    assert meta["interim"] is True and meta["evidence_eligible"] is False
    assert "interim" in meta["evidence_blockers"]
    assert meta["tiers_not_run"] == []  # 아직 묻지 않은 칸은 돌지 않은 칸이 아니다
    refused(tmp_path / "two/r1", f1)  # --interim 없이는 DONE이 있어야 한다


def test_an_interim_score_leaves_out_a_closed_tier_with_an_unasked_item(tmp_path, f1):
    harness = Harness(tmp_path / "live", f1)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        harness.ask(client, "F1-q2")
        harness.feed(client, "near")
        for item_id in DOC_ITEMS["near"][:-1]:
            harness.ask(client, item_id)
        harness.feed(client, "over2")  # near의 과제 구간을 닫는다
        shutil.copytree(harness.run, tmp_path / "left/r1")
    closed = [row["tier"] for row in doubles.lines(tmp_path / "left/r1/metrics.jsonl")
              if (row["row_type"], row["segment"]) == ("segment", "task")]  # fmt: skip
    assert closed == ["in", "near"]
    result, _ = interim(tmp_path / "left/r1", f1, tmp_path / "left.json")
    assert counted(result) == {"in": {"combine": (1, 1)}}


def test_an_interim_score_reads_past_odd_event_lines(tmp_path, f1):
    harness = Harness(tmp_path / "live", f1)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        harness.feed(client, "in")
        harness.ask(client, "F1-q2")
        harness.feed(client, "near")
        shutil.copytree(harness.run, tmp_path / "one/r1")
    odd = [
        {"event": "asked", "item_id": [1], "tier": "in"},
        {"event": "asked", "item_id": "F1-q2", "tier": [1]},
        {"event": "segment-close", "segment": "task", "tier": {}},
    ]
    with open(tmp_path / "one/r1/events.jsonl", "ab") as stream:
        stream.write(b"".join(canon.json_bytes(line) + b"\n" for line in odd))
    result, _ = interim(tmp_path / "one/r1", f1, tmp_path / "one.json")
    assert counted(result) == {"in": {"combine": (1, 1)}}


def test_an_interim_score_stays_out_of_the_run_and_the_world(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    interim(run, f1, tmp_path / "out.json", code=2)  # DONE이 있는 run이다
    refused(run, f1, extra=("--interim",))
    refused(run, f1, extra=("--out", str(tmp_path / "out.json")))
    (run / "DONE").unlink()
    for folder in (run, f1):
        interim(run, f1, folder / "out.json", code=2)


# --- 출력 자리 -------------------------------------------------------------------------------------


def unfinished(run, root, name="open"):
    """`DONE`이 없는 사본. 중간 채점을 받는다."""
    target = root / name / run.name
    shutil.copytree(run, target)
    (target / "DONE").unlink()
    return target


def to_score(run, world, out):
    return ("score", "--interim", "--mode", "gen", "--run-dir", run, "--oracle-dir", world / "oracle",
            "--out", out)  # fmt: skip


def to_report(run, out):
    return ("report", "--run-dir", run, "--out-dir", out)


def nothing_made(root, capsys, argv, says=""):
    """종료 코드 2이고 `root` 아래의 목록과 bytes가 그대로다. 오류의 글에 경로가 없다."""
    before = doubles.tree(root)
    capsys.readouterr()
    assert main.main(list(map(str, argv))) == 2, argv
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1 and says in err and str(root) not in err, err
    assert doubles.tree(root) == before, argv


def made(argv, *files_made):
    assert main.main(list(map(str, argv))) == 0, argv
    assert all(path.is_file() for path in files_made)


def test_an_interim_score_stays_out_of_every_world(tmp_path, worlds, good, capsys):
    """채점에 쓰는 세계만이 아니라 어느 세계의 폴더에도 쓰지 않는다."""
    run = unfinished(good, tmp_path)
    own, other = (Path(shutil.copytree(worlds / name, tmp_path / name)) for name in ("ex_f1", "ex_f2"))
    for world in (own, other):
        for place in places_in(world, tmp_path / f"lk-{world.name}"):
            nothing_made(tmp_path, capsys, to_score(run, own, place))
            nothing_made(tmp_path, capsys, to_score(run, own, place / "out.json"), "the world folder")
        assert files.validate_world_dir(world) == []
    # 적힌 자리가 세계 안이면 그 안의 link가 밖을 가리켜도 거부한다
    (tmp_path / "elsewhere").mkdir()
    (other / "learner/lk").symlink_to(tmp_path / "elsewhere")
    nothing_made(tmp_path, capsys, to_score(run, own, other / "learner/lk/out.json"), "the world folder")
    out = tmp_path / "new/folder/out.json"
    made(to_score(run, own, out), out, out.with_name("out.score_meta.json"))


def test_an_output_stays_out_of_every_run_folder(tmp_path, f1, good, capsys):
    run, ended = unfinished(good, tmp_path), play(tmp_path, f1, run_id="r2")
    own = copy_run(good, tmp_path)
    scored(own, f1)
    scored(ended, f1)
    for folder in (run, ended):
        for place in places_in(folder, tmp_path / f"lk-{folder.name}"):
            nothing_made(tmp_path, capsys, to_score(run, f1, place))
            nothing_made(tmp_path, capsys, to_score(run, f1, place / "out.json"), "the run folder")
    for folder in (own, ended):
        for place in places_in(folder, tmp_path / f"lk2-{folder.name}"):
            nothing_made(tmp_path, capsys, to_report(own, place), "the run folder")
    scored(ended, f1)
    # 이벤트를 잃은 자기 run은 표지가 없어도 run 폴더다
    for folder in (run, own):
        (folder / "events.jsonl").rename(tmp_path / "events")
        for argv in (to_score(run, f1, run / "out.json"), to_report(own, own / "new")):
            nothing_made(tmp_path, capsys, argv, "the run folder")
        (tmp_path / "events").rename(folder / "events.jsonl")
    out = tmp_path / "new/folder"
    made(to_report(own, out), out / "report.json", out / "report.md")


def test_a_folder_that_only_looks_like_a_run_is_not_refused(tmp_path, f1, good, monkeypatch):
    """manifest.json이라는 이름만 있는 폴더와, events.jsonl과 DONE만 있는 원격 작업의 폴더."""
    run, own = unfinished(good, tmp_path), copy_run(good, tmp_path)
    scored(own, f1)
    for name, held in (("named", ["manifest.json"]), ("job", ["events.jsonl", "DONE"])):
        (tmp_path / name).mkdir()
        for file in held:
            (tmp_path / name / file).write_text("{}\n")
    for results in (None, tmp_path):
        if results is not None:
            monkeypatch.setenv("FCL_RESULTS_DIR", str(results))
        for name in ("named", "job"):
            out = tmp_path / name / f"new-{results is None}"
            made(to_report(own, out), out / "report.json")
            made(to_score(run, f1, out / "out.json"), out / "out.json")
            made(to_score(run, f1, tmp_path / name / "out.json"), tmp_path / name / "out.json")


def test_an_output_that_is_a_link_is_refused(tmp_path, f1, good, capsys):
    run, own = unfinished(good, tmp_path), copy_run(good, tmp_path)
    scored(own, f1)
    (tmp_path / "mine").write_text("mine")
    argv = {
        "out.json": to_score(run, f1, tmp_path / "place/out.json"),
        "out.score_meta.json": to_score(run, f1, tmp_path / "place/out.json"),
        "report.json": to_report(own, tmp_path / "place"),
        "report.md": to_report(own, tmp_path / "place"),
    }
    (tmp_path / "place").mkdir()
    for name, words in argv.items():
        link = tmp_path / "place" / name
        for target in (tmp_path / "mine", tmp_path / "none"):
            link.symlink_to(target)
            nothing_made(tmp_path, capsys, words, "is not a regular file")
            link.unlink()
    # 있던 일반 파일은 새로 쓰고, 폴더 자신은 폴더를 가리키는 link여도 된다
    (tmp_path / "way").symlink_to(tmp_path / "place")
    for name in argv:
        (tmp_path / "place" / name).write_text("old")
    made(to_score(run, f1, tmp_path / "way/out.json"))
    made(to_report(own, tmp_path / "way"))
    for name in argv:
        assert (tmp_path / "place" / name).read_text() != "old"


def test_a_place_that_cannot_be_asked_is_not_an_output(tmp_path, f1, good, monkeypatch, capsys):
    """위쪽 폴더의 표지를 묻다가 실패하면, 그 폴더가 무엇이든 쓰지 않는다."""
    run, own = unfinished(good, tmp_path), copy_run(good, tmp_path)
    scored(own, f1)
    world = Path(shutil.copytree(f1, tmp_path / "world"))
    other = Path(shutil.copytree(good, tmp_path / "ended/r3"))
    (tmp_path / "plain").mkdir()
    capsys.readouterr()

    def words(folder):
        return to_score(run, f1, folder / "new/out.json"), to_report(own, folder / "new")

    for folder, names in (
        (world, ["world_manifest.json"]),
        (other, ["world_manifest.json", "manifest.json", "events.jsonl"]),
    ):
        for name in names:
            for argv in words(folder):
                at_each_failure(tmp_path, monkeypatch, capsys, folder / name, argv)
    for name in ("world_manifest.json", "manifest.json"):
        for argv in words(tmp_path / "plain"):
            with monkeypatch.context() as patch:
                fault = doubles.fault_on_lstat(patch, tmp_path / "plain" / name, None)
                nothing_made(tmp_path, capsys, argv)
            assert fault.failed > 0
    for argv in words(tmp_path / "plain"):
        made(argv)


def at_each_failure(root, monkeypatch, capsys, link, argv, *, whole=2, broken=(2,)):
    """`link`를 묻는 lstat이 k번째 한 번만, 또는 늘 실패해도 `root` 아래에 아무것도 만들지 않는다.

    `whole`은 실패가 없을 때의 종료 코드이고 `broken`은 실패할 때의 것이다.
    """
    before = doubles.tree(root)

    def story(number):
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_lstat(patch, link, number)
            code = main.main(list(map(str, argv)))
        out, err = capsys.readouterr()
        assert code in ((whole,) if number == 0 else broken), (number, code, err)
        assert out == "" and err.count("\n") == 1 and str(root) not in err
        assert fault.failed == (fault.met if number is None else min(number, 1))
        assert doubles.tree(root) == before
        return fault.met

    doubles.every_time(story)
    assert story(None) > 0


def test_a_link_that_cannot_be_asked_does_not_let_an_interim_score_in(
    tmp_path, f1, good, monkeypatch, capsys
):
    run, link = copy_run(good, tmp_path), tmp_path / "lk"
    (run / "DONE").unlink()
    link.symlink_to(run)
    argv = ("score", "--interim", "--mode", "gen", "--oracle-dir", f1 / "oracle", "--run-dir")
    for given in ((link, "--out", run / "out.json"), (run, "--out", link / "out.json")):
        at_each_failure(tmp_path, monkeypatch, capsys, link, (*argv, *given))
    # 세계 폴더도 같다
    shutil.copytree(f1, tmp_path / "f1")
    world = tmp_path / "lw"
    world.symlink_to(tmp_path / "f1")
    argv = ("score", "--interim", "--mode", "gen", "--run-dir", run, "--oracle-dir", world / "oracle")
    at_each_failure(
        tmp_path, monkeypatch, capsys, world, (*argv, "--out", tmp_path / "f1/learner/out.json")
    )


def test_a_ledger_is_not_made_beside_a_link_that_cannot_be_asked(
    tmp_path, f1, good, monkeypatch, capsys
):
    run, link = copy_run(good, tmp_path), tmp_path / "lk"
    scored(run, f1)
    link.symlink_to(run)
    capsys.readouterr()
    argv = ("ledger", "append", "--run-dir", link, "--oracle-dir", f1 / "oracle")
    at_each_failure(tmp_path, monkeypatch, capsys, link, argv, whole=3, broken=(2, 3))
    assert not (tmp_path / "ledger.tsv").exists() and not (run.parent / "ledger.tsv").exists()


def test_a_ledger_is_beside_the_run_and_nowhere_else(tmp_path, f1, good, monkeypatch, capsys):
    """`lk/../r1`의 상위는 커널이 여는 run의 곁이다. 그 자리를 모르면 다른 곳에 장부를 만들지 않는다."""
    run, link = copy_run(good, tmp_path), tmp_path / "lk"
    scored(run, f1)
    (run.parent / "sub").mkdir()
    link.symlink_to(run.parent / "sub")
    around = link / ".." / run.name
    book, before = run.parent / "ledger.tsv", doubles.tree(tmp_path)
    argv = ("ledger", "append", "--run-dir", around, "--oracle-dir", f1 / "oracle")

    def story(number):
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_lstat(patch, link, number)
            code = main.main(list(map(str, argv)))
        if number == 0:
            assert code == 0 and len(rows_of(book)) == 1
            book.unlink()
        else:
            # 장부의 자리를 정한 뒤의 실패는 run을 다시 채점하고 줄을 만드는 쪽이 3으로 끝낸다
            assert code in ((2,) if number is None else (2, 3)), number
            assert str(tmp_path) not in capsys.readouterr().err
        assert doubles.tree(tmp_path) == before, number
        return fault.met

    doubles.every_time(story)
    assert story(None) > 0


# --- (8) 장부 줄 ----------------------------------------------------------------------------------


def append(run, world, path, code=0, extra=()):
    oracle = [] if world is None else ["--oracle-dir", str(world / "oracle")]
    argv = ["ledger", "append", "--run-dir", str(run), *oracle, "--ledger", str(path), *extra]
    assert main.main(argv) == code


def rows_of(path):
    return ledger.verify_ledger(path.read_bytes())


@pytest.fixture
def book(tmp_path, f1):
    """한 줄이 있는 장부. 거부된 줄이 bytes를 바꾸지 않는지 보려는 것이다."""
    path = tmp_path / "ledger.tsv"
    run = play(tmp_path / "first", f1, run_id="first")
    scored(run, f1)
    append(run, f1, path)
    return path


def test_a_scored_run_gets_one_line(tmp_path, f1, good_base, capsys):
    run, path = copy_run(good_base, tmp_path), tmp_path / "ledger.tsv"
    scored(run, f1)
    append(run, f1, path)
    (row,) = rows_of(path)
    assert (row["run_id"], row["phase"], row["status"], row["arm"]) == ("r1", "P0", "OK", "base")
    assert "combine=1/1/1" in row["task_score"].split(";")[0]
    assert row["result_sha256"] == canon.sha256_file(run / "result.json")
    head = ledger.ledger_head(path.read_bytes())
    assert f"끝 hash: {head}" in capsys.readouterr().out
    before = path.read_bytes()
    append(run, f1, path, code=3)  # 같은 run_id
    scored(run, f1)
    assert path.read_bytes() == before
    assert main.main(["ledger", "show", "--ledger", str(path)]) == 0
    shown = capsys.readouterr().out
    assert f"끝 hash: {head}" in shown and '"run_id": "r1"' in shown


@pytest.mark.parametrize("status", ["OK", "INVALID", "FAILED"])
def test_ledger_append_checks_phase_before_writing(tmp_path, f1, capsys, status):
    book = tmp_path / "ledger.tsv"
    expected = "Trial_2"
    if status == "FAILED":
        run, world, extra = killed(tmp_path, f1), None, ("--failed", "interrupted")
    else:
        code = {**GIT, "dirty": True, "diff_sha256": "e" * 64} if status == "INVALID" else GIT
        run, world, extra = play(tmp_path, f1, code=code), f1, ()
        scored(run, f1, code=3 if status == "INVALID" else 0)
    before = doubles.tree(tmp_path)
    for invalid in ("", "bad phase", "phase/other", "phase\n", "x" * 33):
        append(run, world, book, code=2, extra=(*extra, "--phase", invalid))
        assert not book.exists() and doubles.tree(tmp_path) == before
    append(run, world, book, extra=(*extra, "--phase", expected))
    (row,) = rows_of(book)
    assert (row["phase"], row["status"]) == (expected, status)
    before = doubles.tree(tmp_path)
    capsys.readouterr()
    append(run, world, book, code=3, extra=(*extra, "--phase", expected))
    assert "already in the ledger" in capsys.readouterr().err
    append(run, world, book, code=3, extra=(*extra, "--phase", "Other"))
    assert "LEDGER_MISMATCH" in (wrong := capsys.readouterr().err) and "another phase" in wrong
    assert doubles.tree(tmp_path) == before


def test_a_ledger_is_not_kept_in_the_run_folder(tmp_path, f1, good, capsys):
    """그 run의 폴더에 장부가 생기면 다음 채점이 목록 밖의 파일로 본다."""
    run, dead = copy_run(good, tmp_path), killed(tmp_path / "dead", f1, run_id="dead")
    scored(run, f1)
    links = tmp_path / "lk", tmp_path / "lk-dead"
    for link, folder in zip(links, (run, dead), strict=True):
        link.symlink_to(folder)
    failed = ("--failed", "killed")
    for name in ("ledger.tsv", "outputs/reasks.jsonl", "new/ledger.tsv"):
        for link, folder, more in zip(
            links, (run, dead), (("--oracle-dir", f1 / "oracle"), failed), strict=True
        ):
            for given, place in ((folder, folder), (folder, link), (link, folder)):
                argv = ("ledger", "append", "--run-dir", given, "--ledger", place / name, *more)
                nothing_made(tmp_path, capsys, argv, "outside the run folder")
    scored(run, f1)
    # 곁의 기본 장부와 따로 준 장부
    made(("ledger", "append", "--run-dir", run, "--oracle-dir", f1 / "oracle"))
    assert len(rows_of(run.parent / "ledger.tsv")) == 1
    append(run, f1, tmp_path / "another.tsv")
    append(dead, None, tmp_path / "another.tsv", extra=failed)
    assert [row["status"] for row in rows_of(tmp_path / "another.tsv")] == ["OK", "FAILED"]


def test_an_invalid_run_keeps_a_line_without_a_score(tmp_path, f1, book):
    run = play(tmp_path, f1, code={**GIT, "dirty": True, "diff_sha256": "e" * 64})
    result, _ = scored(run, f1, code=3)
    assert "커밋하지 않은 코드로 돈 run (KS-02)" in result["invalid_reasons"]
    append(run, f1, book)
    row = rows_of(book)[1]
    assert (row["run_id"], row["status"], row["task_score"]) == ("r1", "INVALID", None)
    assert row["task_calls"] == 12


def test_a_run_is_scored_before_its_line(tmp_path, f1, good, book):
    before = book.read_bytes()
    run = copy_run(good, tmp_path)
    append(run, f1, book, code=2)
    append(run, None, book, code=2)
    assert book.read_bytes() == before


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_prediction_changed_after_the_end_has_no_line(tmp_path, f1, good, book, when, capsys):
    before = book.read_bytes()
    run = copy_run(good, tmp_path)
    if when == "after":
        scored(run, f1)

    def change(predictions):
        predictions[0]["raw_text"] = "glowed"
        return predictions

    edit_lines(run / "outputs/predictions.jsonl", change)
    if when == "before":
        result, meta = scored(run, f1, code=3)
        assert meta["ledger_checks"]["done_files"] is False
        assert "LEDGER_MISMATCH" in result["invalid_reasons"]
    append(run, f1, book, code=3)
    assert "LEDGER_MISMATCH" in capsys.readouterr().err
    assert book.read_bytes() == before


END_MARKS = {
    "torn": b"{",
    "list": b"[]",
    "no fields": b"{}",
    "too deep": b"[" * 100_000,
    "folder": None,
}


@pytest.mark.parametrize("data", END_MARKS.values(), ids=END_MARKS)
def test_a_run_whose_end_mark_is_not_read_has_no_line(tmp_path, f1, good, book, data, capsys):
    before = book.read_bytes()
    run = copy_run(good, tmp_path)
    (run / "DONE").unlink()
    if data is None:
        (run / "DONE").mkdir()
    else:
        (run / "DONE").write_bytes(data)
    result, meta = scored(run, f1, code=3)
    assert meta["ledger_checks"]["done_files"] is False
    assert any(reason.startswith("DONE을 읽지 못함") for reason in result["invalid_reasons"])
    capsys.readouterr()
    append(run, f1, book, code=3)
    assert "LEDGER_MISMATCH: DONE cannot be read (" in capsys.readouterr().err
    assert book.read_bytes() == before
    # 보고서는 비용과 점수 없이 그 run을 싣는다
    assert main.main(["report", "--run-dir", str(run), "--out-dir", str(tmp_path / "report")]) == 0
    (shown,) = json.loads((tmp_path / "report/report.json").read_bytes())["runs"]
    assert shown["costs"] == "NOT RUN" and shown["invalid_reasons"] == result["invalid_reasons"]


@pytest.mark.parametrize(
    ("name", "places"),
    [
        ("result.json", {"tiers__in__by_type__combine__correct": 0,
                         "tiers__in__by_type__combine__accuracy": 0.0}),
        ("score_meta.json", {"rehearsal": True}),
    ],
)  # fmt: skip
def test_scoring_files_edited_by_hand_have_no_line(tmp_path, f1, good, book, name, places, capsys):
    """두 파일은 `DONE` 뒤에 생겨 목록에 없다. 다시 채점한 것과의 대조만이 잡는다."""
    before = book.read_bytes()
    run = copy_run(good, tmp_path)
    scored(run, f1)
    edit_json(run / name, **places)
    append(run, f1, book, code=3)
    assert f"gives another {name}" in capsys.readouterr().err
    assert book.read_bytes() == before


def test_the_chain_and_the_head_are_checked(tmp_path, f1, book):
    for name in ("second", "third"):
        run = play(tmp_path / name, f1, run_id=name)
        scored(run, f1)
        append(run, f1, book)
    data = book.read_bytes()
    head = ledger.ledger_head(data)

    def verify(changed, code, *extra):
        path = tmp_path / "copy.tsv"
        path.write_bytes(changed)
        assert main.main(["ledger", "verify", "--ledger", str(path), *extra]) == code

    lines = data.splitlines(keepends=True)
    assert len(lines) == 4
    verify(data, 0)
    verify(data, 0, "--expected-head", head)

    def one_byte(number, old, new):
        """그 줄의 한 bytes를 바꾼다. 줄의 형식은 그대로 맞는다."""
        changed = list(lines)
        changed[number] = changed[number].replace(old, new)
        assert changed[number] != lines[number] and len(changed[number]) == len(lines[number])
        return b"".join(changed)

    verify(one_byte(2, b"\tsecond\t", b"\tsecont\t"), 3)
    # 끝 줄을 고친 것과 잘라 낸 것은 밖에 적어 둔 끝 hash로만 안다
    for changed in (one_byte(3, b"\tthird\t", b"\tthirt\t"), b"".join(lines[:3])):
        verify(changed, 0)
        verify(changed, 3, "--expected-head", head)
    assert main.main(["ledger", "verify", "--ledger", str(tmp_path / "none.tsv")]) == 2


# --- DONE 없이 죽은 run ----------------------------------------------------------------------------


def killed(root, world, **changes):
    """둘째 칸까지 돈 순간의 run 폴더의 사본: 그때 강제로 끝난 run이다."""
    harness = Harness(root / "live", world, **changes)
    target = root / "runs" / harness.run_id
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        for tier in harness.tiers[:2]:
            harness.feed(client, tier)
            for item_id in harness.asked_in(tier):
                harness.ask(client, item_id)
        shutil.copytree(harness.run, target)
    return target


def test_a_run_that_died_gets_a_failed_line_without_scoring(tmp_path, f1, book, capsys):
    run = killed(tmp_path, f1)
    before = doubles.tree(run)
    append(run, f1, book, code=2, extra=("--failed", "killed"))  # 채점하지 않는다
    append(run, None, book, extra=("--failed", "the process was killed"))
    assert "the process was killed" in capsys.readouterr().out
    assert doubles.tree(run) == before
    row = rows_of(book)[1]
    assert (row["run_id"], row["status"]) == ("r1", "FAILED")
    assert (row["task_score"], row["result_sha256"]) == (None, None)
    assert row["metrics_sha256"] == canon.sha256_file(run / "metrics.jsonl")


@pytest.mark.parametrize("damage", ["torn", "gone"])
def test_a_failed_line_takes_a_broken_ledger(tmp_path, f1, book, damage):
    run = killed(tmp_path, f1)
    path = run / "metrics.jsonl"
    if damage == "torn":
        path.write_bytes(path.read_bytes()[:-9])
        with open(run / "events.jsonl", "ab") as stream:
            stream.write(b'{"event": "susp')  # 쓰다 만 줄이다
    else:
        path.unlink()
    append(run, None, book, extra=("--failed", "killed"))
    row = rows_of(book)[1]
    assert (row["status"], row["tiers"], row["task_calls"]) == ("FAILED", None, None)
    assert (row["metrics_sha256"] is None) == (damage == "gone")


def test_only_a_run_that_died_is_a_failed_one(tmp_path, f1, good, book):
    before = book.read_bytes()
    failed = ("--failed", "killed")
    append(copy_run(good, tmp_path / "ended"), None, book, code=2, extra=failed)
    append(killed(tmp_path / "blank", f1), None, book, code=2, extra=("--failed", " "))
    harness = Harness(tmp_path / "paused", f1)
    harness.arguments["config"] = replace(harness.arguments["config"], on_shutdown="suspend")
    append(harness.play(), None, book, code=2, extra=failed)
    run = killed(tmp_path / "unread", f1)
    save(run / "manifest.json", b"{")
    append(run, None, book, code=2, extra=failed)
    (run / "manifest.json").unlink()
    append(run, None, book, code=2, extra=failed)
    assert book.read_bytes() == before


def test_a_live_run_and_a_link_to_a_run_have_no_failed_line(tmp_path, f1, book, capsys):
    before, failed = book.read_bytes(), ("--failed", "killed")
    harness = Harness(tmp_path / "live", f1)
    with doubles.running(**harness.arguments) as client:
        client.ok("session_start", harness.payload)
        append(harness.run, None, book, code=2, extra=failed)
        assert "still running" in capsys.readouterr().err
    link = tmp_path / "r1"
    link.symlink_to(harness.run)
    append(link, None, book, code=3, extra=failed)
    assert "LEDGER_MISMATCH" in capsys.readouterr().err and book.read_bytes() == before
    append(harness.run, None, book, extra=failed)
    assert rows_of(book)[1]["status"] == "FAILED"


def test_a_failed_line_needs_the_identity_of_the_run(tmp_path, f1, book, capsys):
    before = book.read_bytes()
    failed = ("--failed", "killed")
    run = killed(tmp_path / "a", f1)
    renamed = run.with_name("r2")
    shutil.copytree(run, renamed)
    append(renamed, None, book, code=3, extra=failed)
    assert "LEDGER_MISMATCH" in capsys.readouterr().err
    other = killed(tmp_path / "b", f1, seeds={"harness_seed": 6})  # 이름이 같은 다른 run
    save(run / "manifest.json", (other / "manifest.json").read_bytes())
    append(run, None, book, code=3, extra=failed)
    assert "LEDGER_MISMATCH" in capsys.readouterr().err
    (other / "events.jsonl").unlink()  # 봉인한 값을 모른다
    append(other, None, book, code=3, extra=failed)
    assert book.read_bytes() == before


def test_a_session_without_a_world_has_no_failed_line(tmp_path, book):
    before = book.read_bytes()
    target = tmp_path / "runs/r1"
    payload = doubles.start_payload(tmp_path / "live", seeds={"world_seed": None})
    with doubles.running() as client:
        client.ok("session_start", payload)
        client.feed(1)
        shutil.copytree(tmp_path / "live/runs/r1", target)
    append(target, None, book, code=2, extra=("--failed", "killed"))
    assert book.read_bytes() == before


# --- (13) 명령과 경계 -------------------------------------------------------------------------------


def outside(argv):
    """등록표와 확장이 부르는 시험용 명령."""
    print("outside", *argv)
    return 7


def test_a_registered_command_and_an_extension_are_called(capsys):
    path = f"{__name__}:outside"
    table = {"fcl-eval": {"probe": registry.Command(path, "시험용 명령")}}
    extensions = scoring.ScoringExtensions()
    extensions.register("melete", path)
    given = {"commands": table, "extensions": extensions}
    for name in ("probe", "melete"):
        assert main.main([name, "--help", "x"], **given) == 7
        assert capsys.readouterr().out == "outside --help x\n"
    with pytest.raises(SystemExit) as caught:
        main.main(["--help"], **given)
    shown = capsys.readouterr().out
    assert caught.value.code == 0 and "probe" in shown and "melete" in shown
    with pytest.raises(SystemExit) as caught:
        main.main(["probe"])  # 등록하지 않았다
    assert caught.value.code == 2


def test_a_name_belongs_to_one_command():
    extensions = scoring.ScoringExtensions()
    extensions.register("score", f"{__name__}:outside")
    assert main.main(["score"], extensions=extensions) == 1


@pytest.mark.parametrize("words", [(), ("score",), ("report",), ("ledger",), ("ledger", "append")])
def test_the_installed_command_shows_its_help(words):
    command = [str(clean_tree.VENV_BIN / "fcl-eval"), *words, "--help"]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("usage: fcl-eval") and "구현되지 않았다" not in done.stdout


def test_the_scoring_process_loads_no_model_code(tmp_path, f1, good_base):
    run = copy_run(good_base, tmp_path)
    code = (
        "import sys; from fcl.bench.eval.main import main; code = main(sys.argv[1:]);"
        "names = ('torch', 'transformers', 'fcl.runtime.server', 'fcl.runtime.backend', "
        "'fcl.model');"
        "print([n for n in sys.modules if n in names]); sys.exit(code)"
    )
    argv = ["score", "--run-dir", run, "--oracle-dir", f1 / "oracle", "--mode", "gen"]
    done = subprocess.run([sys.executable, "-c", code, *map(str, argv)], cwd=clean_tree.SOURCE,
                          capture_output=True, text=True, timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1] == "[]"


def test_the_scorer_neither_aggregates_nor_judges():
    folder = clean_tree.SOURCE / "fcl/bench/eval"
    trees = {name: ast.parse((folder / name).read_text())
             for name in os.listdir(folder) if name.endswith(".py")}  # fmt: skip
    assert {"score.py", "integrity.py", "report.py", "main.py"} <= set(trees)
    states = []
    for name, tree in trees.items():
        for node in ast.walk(tree):
            named = getattr(node, "id", getattr(node, "attr", None))
            assert named != "aggregate", name
            assert not (isinstance(node, ast.alias) and node.name == "aggregate"), name
            if isinstance(node, ast.Call):
                called = getattr(node.func, "id", getattr(node.func, "attr", None))
                given = {keyword.arg: keyword.value for keyword in node.keywords}
                if called == "RunState":
                    states.append((given["status"].value, given["grade"].value))
                elif called == "replace":
                    assert not {"status", "grade", None} & set(given), name
    assert states == [("NOT RUN", 0)]


# --- 실제 명령과 실제 backend --------------------------------------------------------------------------


def test_the_commands_run_from_a_clean_copy_with_a_tiny_model(tmp_path, f1):
    """무작위 초기화 소형 모델, 근거 아님. `fcl-runtime`과 `fcl-eval`을 자식 프로세스로 부른다."""
    code = clean_tree.make(tmp_path / "code")
    made = clean_tree.run(code, "python", "-m", "tests.p0.tiny_model", "--out",
                          tmp_path / "model", "--seed", 0)  # fmt: skip
    assert made.returncode == 0, made.stderr
    harness = Harness(tmp_path, f1, arm="base")
    config = harness.arguments["config"]
    (tmp_path / "config.json").write_text(json.dumps({
        "model_dir": str(tmp_path / "model"), "rendering": "doc", "readout_mode": "gen",
        "tiers": [{"tier": tier.name, "pieces": tier.pieces} for tier in config.tiers],
        "world": dict(config.world),
    }))  # fmt: skip
    payload = {**harness.payload, "base": "local:fcl-tests/random-init-tiny"}
    process = subprocess.Popen(
        [str(clean_tree.VENV_BIN / "fcl-runtime"), "--config", str(tmp_path / "config.json")],
        cwd=code, env=clean_tree.environ(code), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )  # fmt: skip
    with process:
        client = doubles.Client(process.stdin, process.stdout)
        client.ok("session_start", payload)
        for tier in harness.tiers:
            harness.feed(client, tier)
            for item_id in harness.asked_in(tier):
                assert harness.ask(client, item_id).error is None
        client.ok("shutdown")
        process.stdin.close()
        assert process.wait(60) == 0
    harness.write_carried()
    assert records.read_done(harness.run)["status"] == "OK"

    own = ("--run-dir", harness.run, "--oracle-dir", f1 / "oracle")
    done = clean_tree.run(code, "fcl-eval", "score", *own, "--mode", "gen")
    assert done.returncode == 0, done.stdout + done.stderr
    result = scoring.read_result(harness.run / "result.json")
    meta = json.loads((harness.run / "score_meta.json").read_bytes())
    assert (result["status"], result["grade"], result["ledger_match"]) == ("NOT RUN", 0, True)
    assert meta["code_source"] == "git" and meta["rehearsal"] is True
    assert (meta["stream_match"], meta["question_match"]) == (True, True)
    assert meta["evidence_blockers"] == ["weights_origin"]

    done = clean_tree.run(code, "fcl-eval", "ledger", "append", *own)
    assert done.returncode == 0, done.stderr
    (row,) = rows_of(tmp_path / "runs/ledger.tsv")
    assert (row["status"], row["phase"]) == ("OK", "P0")
    done = clean_tree.run(code, "fcl-eval", "report", "--run-dir", harness.run, "--out-dir",
                          tmp_path / "report")  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert "무작위 초기화 모델, 근거 아님" in (tmp_path / "report/report.md").read_text()
    assert not [name for _, _, names in os.walk(code) for name in names if name.endswith(".pyc")]


@pytest.mark.parametrize("comparison", ["question_text", "stream_order"])
def test_a_real_comparison_failure_cannot_gain_evidence_by_editing_meta(
    tmp_path, f1, comparison,
):
    run = promoted_comparison_run(tmp_path, f1, comparison)

    with pytest.raises(ContractError) as rejected:
        score.check_scored_with_done(integrity.open_run(run))

    assert rejected.value.code == LEDGER_MISMATCH


def test_a_changed_comparison_proof_is_refused(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    proof = run / integrity.SCORE_COMPARISONS_FILE
    original = proof.read_bytes()
    first = b"0" if original[:1] != b"0" else b"1"
    proof.write_bytes(first + original[1:])
    before = doubles.tree(run)

    with pytest.raises(ContractError) as rejected:
        score.check_scored_with_done(integrity.open_run(run))

    assert rejected.value.code == LEDGER_MISMATCH
    assert doubles.tree(run) == before


def test_a_legacy_true_comparison_needs_the_verified_world(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    _, meta = scored(run, f1)
    assert meta["stream_match"] is True and meta["question_match"] is True
    assert meta["evidence_eligible"] is True
    make_legacy_scored_files(run)

    with pytest.raises(ContractError) as unverified:
        score.check_scored_with_done(integrity.open_run(run))
    assert unverified.value.code == LEDGER_MISMATCH

    record = json.loads(report.build([run], oracle_dir=f1 / "oracle")[report.REPORT_JSON])
    assert record["runs"][0]["evidence_eligible"] is True


def test_an_ineligible_legacy_comparison_is_returned_as_unknown(tmp_path, f1):
    run = play(tmp_path, f1, origin="random-init")
    _, original = scored(run, f1)
    assert original["stream_match"] is True and original["question_match"] is True
    assert original["evidence_eligible"] is False
    make_legacy_scored_files(run)
    before = doubles.tree(run)

    _, meta, done = score.check_scored_with_done(integrity.open_run(run))

    assert not (run / integrity.SCORE_COMPARISONS_FILE).exists()
    assert done["status"] == "OK"
    assert meta["stream_match"] is None and meta["stream_difference"] is None
    assert meta["question_match"] is None and meta["question_difference"] is None
    assert meta["evidence_eligible"] is False
    assert meta["evidence_blockers"] == ["weights_origin", "stream_match", "question_match"]
    assert doubles.tree(run) == before


def test_a_legacy_meta_promotion_is_rejected_against_the_world(tmp_path, f1):
    run = promoted_comparison_run(tmp_path, f1, "question_text")
    make_legacy_scored_files(run)

    with pytest.raises(ContractError) as rejected:
        report.build([run], oracle_dir=f1 / "oracle")

    assert rejected.value.code == LEDGER_MISMATCH


def test_an_existing_diagnostic_score_cannot_gain_evidence_by_editing_meta(
    tmp_path, monkeypatch,
):
    from fcl.contracts import registry
    from fcl.contracts.diagnostic import DIAGNOSTIC_ARMS
    from tests.p0.test_data_names import build_test_counter
    from tests.p0.test_oracle_ctx import _harness
    from tests.p0.test_world_generate import write_folder

    check_arm = registry.check_arm

    def permit_diagnostic(group, arm):
        if group != "transformer" or arm not in DIAGNOSTIC_ARMS:
            return check_arm(group, arm)

    monkeypatch.setattr(registry, "check_arm", permit_diagnostic)
    tokenizer_dir = tmp_path / "tokenizer"
    tokenizer_dir.mkdir()
    counter = build_test_counter(tokenizer_dir)
    world = write_folder(tmp_path, "dev", 1000000, counter)
    tokenizer = tokenizer_dir / "tokenizer.json"
    harness, _ = _harness((world, counter, tokenizer), tmp_path, served_w=40)
    run = harness.play()

    _, original = scored(run, world.path, extra=("--tokenizer", str(tokenizer)))
    assert original["evidence_eligible"] is False
    assert original["evidence_blockers"] == ["diagnostic_arm"]
    _, checked, done = score.check_scored_with_done(integrity.open_run(run))
    assert checked == original and done["status"] == "OK"
    clean_report = json.loads(report.build(
        [run], oracle_dir=world.path / "oracle", tokenizer=tokenizer,
    )[report.REPORT_JSON])["runs"][0]
    assert clean_report["evidence_eligible"] is False
    assert clean_report["evidence_blockers"] == ["diagnostic_arm"]

    edit_json(
        run / score.SCORE_META_FILE,
        evidence_eligible=True,
        evidence_blockers=[],
        carried_items={"in": 99},
    )
    expected = (LEDGER_MISMATCH, "report: score metadata does not match the verified score")
    rejected = []
    for check in (
        lambda: score.check_scored_with_done(integrity.open_run(run)),
        lambda: report.build([run], oracle_dir=world.path / "oracle", tokenizer=tokenizer),
    ):
        try:
            check()
        except ContractError as error:
            rejected.append((error.code, error.message))
        else:
            rejected.append(None)
    assert rejected == [expected, expected]


def test_a_diagnostic_unavailable_is_compared_with_the_sealed_prompt_tokenizer(
    tmp_path, monkeypatch,
):
    from fcl.contracts import registry
    from fcl.contracts.diagnostic import DIAGNOSTIC_ARMS
    from tests.p0.test_data_names import build_test_counter
    from tests.p0.test_oracle_ctx import _harness
    from tests.p0.test_world_generate import write_folder

    check_arm = registry.check_arm

    def permit_diagnostic(group, arm):
        if group != "transformer" or arm not in DIAGNOSTIC_ARMS:
            return check_arm(group, arm)

    monkeypatch.setattr(registry, "check_arm", permit_diagnostic)
    tokenizer_dir = tmp_path / "tokenizer"
    tokenizer_dir.mkdir()
    counter = build_test_counter(tokenizer_dir)
    world = write_folder(tmp_path, "dev", 1000000, counter)
    tokenizer = tokenizer_dir / "tokenizer.json"
    harness, _ = _harness((world, counter, tokenizer), tmp_path)
    counter.count = lambda _text: 4096
    run = harness.play()
    unavailable = [
        event for event in doubles.lines(run / "events.jsonl")
        if event["event"] == "unavailable"
    ]
    assert unavailable

    result, meta = scored(run, world.path, extra=("--tokenizer", str(tokenizer)))
    assert result["invalid_reasons"] == []
    assert meta["question_match"] is False
    assert meta["question_difference"] == {
        "kind": "unavailable",
        "item_id": unavailable[0]["item_id"],
        "tier": unavailable[0]["tier"],
    }
    published = report.describe_run(
        run, oracle_dir=world.path / "oracle", tokenizer=tokenizer,
    )
    assert published["evidence_blockers"] == ["question_match", "diagnostic_arm"]

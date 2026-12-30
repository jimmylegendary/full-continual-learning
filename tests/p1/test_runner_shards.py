"""shard 하나의 일. 소형 모델로 판정 세계 하나와 k 하나를 돌고, context 둘로 줄인 세계로 묶음과 발산을 본다.

여기의 수와 답은 배선의 확인이다. SPK-1의 결과가 아니다.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

import pytest
import torch

from experiments.p1.spk1.common import ids, lm, rows, shard
from experiments.p1.spk1.common.codehash import REPO_ROOT
from experiments.p1.spk1.judge import __main__ as judge_command
from experiments.p1.spk1.judge import cell, rules, score
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner import plan, shards
from experiments.p1.spk1.runner.world import World
from experiments.p1.spk1.toy_world import bank
from fcl.model.fast import store
from fcl.model.fast.attach import attach
from fcl.model.fast.branch import BranchSpec, a0_sha256
from fcl.runtime import manifest as runtime
from tests.p1.test_runner_files import (
    CAL,
    MAIN,
    PAIR,
    Place,
    answers,
    branch_metas,
    counts,
    driver,
    environment,
    keep_memory,
    reduce,
    results,
)
from tests.p1.test_world_common import table
from tests.p1.test_world_common import world as real_world

README = (REPO_ROOT / "experiments/p1/spk1/README.md").read_text(encoding="utf-8")
CONTROL, WRITE = f"spk1_s135_{MAIN}_control", f"spk1_s135_{MAIN}_write_k1"
TEXT = "spk1_s135_empty_general-text"
KINDS = {"다른 표면": ["diff"], "같은 표면": ["same"], "2-hop": ["hop2"]}
READINGS = {"조각 직후": "solo", "누적 `v5`": "v5", "누적 `v6`": "v6"}


def kind(row: dict) -> str:
    return row["question_id"].rpartition("/")[2]


# --- 세계 하나와 k 하나 전부 ------------------------------------------------------------------


@pytest.fixture(scope="module")
def full(tmp_path_factory) -> tuple[Place, Path]:
    """판정 세계 하나, k 하나를 명령줄로 끝까지 돈 것(자식 둘, 보조 생성의 묶음 8)."""
    place = Place(tmp_path_factory.mktemp("full"))
    out = place.root / "run"
    given = ["--settings", place.settings("settings", eta="10"), "--procs", 2]
    done = subprocess.run(
        [*driver(place), *place.argv("judge", out, *given)],
        cwd=REPO_ROOT, env=environment(), capture_output=True, text=True,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return place, out


def test_the_counters_are_those_of_the_plan(full):
    """이 부분의 생성은 write 2,840, wrong 1,880이다."""
    _, out = full
    stage = json.loads((out / "stage.json").read_bytes())
    planned = plan.judgement_plan(["s135"], [MAIN], [1])
    expected = {**planned["counts"], **planned["outside"]}
    assert expected == {
        "write_steps": 88, "generations": 9360, "general_text": 544,
        "function_check": 6, "restore_check": 112, "reconstruction": 40,
    }  # fmt: skip
    assert stage["planned"] == stage["done"] == expected and stage["not_done"] == {}
    conditions = Counter(row["condition"] for row in answers(out, WRITE))
    assert conditions == {"write": 2840, "wrong": 1880}
    counters = counts(out, WRITE)["counters"]
    assert counters["main"]["questions"] + counters["aux"]["questions"] == 4720
    assert counters["general-text"]["forward_calls"] == 16 * 32
    assert (out / "judge/result.json").is_file() and (out / "judge/tables.md").is_file()


def test_every_file_says_that_it_is_a_rehearsal(full):
    _, out = full
    for path in (out / "stage.json", out / "judge/result.json"):
        assert json.loads(path.read_bytes())["counts_as_evidence"] is False
    for name in (TEXT, CONTROL, WRITE):
        config = json.loads((results(out, name) / "config.json").read_bytes())
        assert config["counts_as_evidence"] is False and config["model"]["id"] == ids.TINY_MODEL_ID
        assert counts(out, name)["counts_as_evidence"] is False


def test_the_main_questions_are_asked_one_by_one(full):
    _, out = full
    for name in (CONTROL, WRITE):
        counters = counts(out, name)["counters"]
        assert counters["main"]["generate_calls"] == counters["main"]["questions"] == 1600
        assert counters["aux"]["generate_calls"] < counters["aux"]["questions"] / 4


def test_the_conditions_of_every_reading_are_those_of_the_readme(full):
    """README.md 6.1절의 표를 answers에서 센다. `base`는 다시 쓴 답이 답 행을 만들지 않는다."""
    _, out = full
    found = Counter(
        (row["reading"], kind(row), row["condition"])
        for name in (CONTROL, WRITE)
        for row in answers(out, name)
    )
    expected = Counter()
    for reading, what, number, *marks in table(README, "판독"):
        named = KINDS.get(what.split("(")[0], ["revise", "keep"])
        for condition, mark in zip(ids.CONDITIONS, marks, strict=True):
            for one in named:
                if mark == "돌린다":
                    expected[READINGS[reading], one, condition] = int(number) // len(named)
    assert found == expected and sum(found.values()) == 9360
    keys = [(r["question_id"], r["reading"], r["condition"]) for n in (CONTROL, WRITE)
            for r in answers(out, n)]  # fmt: skip
    assert len(set(keys)) == len(keys)


def in_order(found) -> list[tuple]:
    """(판독, 종류, 조건, 이어진 답의 수): 답 행의 차례."""
    listed = []
    for row in found:
        place = (row["reading"], kind(row), row["condition"])
        if not listed or listed[-1][0] != place:
            listed.append([place, 0])
        listed[-1][1] += 1
    return [(*place, count) for place, count in listed]


def test_the_control_asks_the_eighteen_hundred_base_questions_in_this_order(full):
    """`base` 1,800개를 묻고 나서 `ctx` 2,840개를 묻는다. 조각 직후의 2-hop은 끝에 있다."""
    _, out = full
    assert in_order(answers(out, CONTROL)) == [
        ("solo", "diff", "base", 800), ("solo", "same", "base", 800), ("v5", "hop2", "base", 200),
        ("solo", "diff", "ctx", 800), ("solo", "same", "ctx", 800), ("v5", "diff", "ctx", 800),
        ("v5", "hop2", "ctx", 200), ("v6", "revise", "ctx", 80), ("v6", "keep", "ctx", 80),
        ("solo", "hop2", "ctx", 80),
    ]  # fmt: skip


def test_the_control_without_the_cumulative_readings_makes_the_two_hops_of_the_piece(
    small, tmp_path
):
    """context 둘로 줄인 세계에서 누적 판독까지 뺀 것. `base` 2-hop을 조각 직후의 자리에서 만들고, 채점은
    그 행을 받는다."""
    left = Recorded(*small, tmp_path / "run", [CONTROL], skip=3)
    assert left.outcomes[CONTROL].status == "OK"
    found = answers(left.out, CONTROL)
    assert in_order(found) == [
        ("solo", "diff", "base", 200), ("solo", "hop2", "base", 20), ("solo", "diff", "ctx", 200),
        ("solo", "hop2", "ctx", 20),
    ]  # fmt: skip
    world = score.World(reduce(MAIN, PAIR))
    grades = score.grade(world, found)
    made = [key for key in grades if key[2] == "base" and key[1] == "solo"]
    assert len(made) == 220


def test_the_runner_and_the_scoring_use_one_list_of_the_places_of_base():
    assert plan.CONTROL_ORDER["base"] == tuple(score.BASE_MADE)


def test_the_limit_of_new_tokens_is_the_same_everywhere(full):
    _, out = full
    longest = defaultdict(int)
    for name in (CONTROL, WRITE):
        for row in answers(out, name):
            longest[row["condition"]] = max(longest[row["condition"]], len(row["output_token_ids"]))
            assert (row["stop_reason"] == "eos") or len(row["output_token_ids"]) == 16
    assert longest == dict.fromkeys(ids.CONDITIONS, 16)


def places(metas) -> dict[tuple[str, str], dict]:
    """(context, 판독) -> meta."""
    found = {}
    for meta in metas.values():
        one = ids.parse_branch_id(meta["branch_id"])
        found[one.context, one.reading] = meta
    return found


def test_the_branches_and_what_was_written_into_them(full):
    place, out = full
    metas = places(branch_metas(out, WRITE))
    contexts = [f"{MAIN}/c{c}" for c in range(8)]
    assert len(metas) == 40 + 48
    a0 = a0_of(place)
    for context in contexts:
        pieces = [*(f"{context}/p{n}" for n in range(1, 6)), f"{context}/r1"]
        for number, piece in enumerate(pieces[:5], start=1):
            solo = metas[context, f"solo-p{number}"]
            assert solo["source_root_ids"] == [piece] and solo["parent_versions"] == []
        for number in range(1, 7):
            meta = metas[context, f"v{number}"]
            parent = [] if number == 1 else [metas[context, f"v{number - 1}"]["branch_id"]]
            assert meta["source_root_ids"] == pieces[:number]
            assert meta["parent_versions"] == parent
        assert (context, "solo-p6") not in metas
    assert {meta["a0_sha256"] for meta in metas.values()} == {a0}
    assert {meta["init_seed"] for meta in metas.values()} == {0}
    assert {meta["diverged"] for meta in metas.values()} == {False}


def a0_of(place: Place) -> str:
    loaded = lm.load_base(place.tiny)
    with attach(loaded.model, BranchSpec(), init_seed=0) as attachment:
        return a0_sha256(attachment.state)


def test_every_first_write_starts_from_the_empty_branch(full):
    """조각 직후의 쓰기는 모두, 누적은 첫 조각만 첫 손실이 빈 가지에서의 손실이다."""
    place, out = full
    loaded = lm.load_base(place.tiny)
    world = World(place.worlds / MAIN)
    metas = places(branch_metas(out, WRITE))
    for piece in world.originals:
        context, number = ids.parse_piece_id(piece)
        tokens = loaded.tokenizer(world.pieces[piece], add_special_tokens=False).input_ids
        total, count = lm.window_nll(
            loaded.model, tokens, counters=lm.Counters(), phase="judgement"
        )
        empty = pytest.approx(total / count, rel=1e-5)
        assert metas[context, f"solo-p{number}"]["losses"] == [empty]
        assert (metas[context, f"v{number}"]["losses"] == [empty]) == (number == 1)


def test_the_neighbour_question_is_asked_to_the_branch_of_the_neighbour(full):
    """`wrong`의 가지는 이웃 context의 같은 번호 조각(누적은 이웃의 v5)을 쓴 가지다."""
    _, out = full
    metas = branch_metas(out, WRITE)
    for row in answers(out, WRITE):
        asked, branch = ids.parse_question_id(row["question_id"]), row["branch_id"]
        assert branch in metas
        written = ids.parse_branch_id(branch)
        own, c = ids.parse_context_id(asked.context)
        expected = c if row["condition"] == "write" else (c + 4) % 8
        assert written.context == ids.context_id(own, expected)
        if row["reading"] == "solo":
            (piece,) = metas[branch]["source_root_ids"]
            assert written.reading == f"solo-p{ids.parse_piece_id(piece)[1]}"
        else:
            assert written.reading == row["reading"]


def test_the_answers_come_from_the_branch_they_name(full):
    """저장한 가지를 다시 끼우면 그 가지의 `write`와 `wrong`이 token까지 그대로 나온다."""
    place, out = full
    world = World(place.worlds / MAIN)
    loaded = lm.load_base(place.tiny)
    stops = loaded.stop_token_ids
    found = {(r["question_id"], r["condition"]): r for r in answers(out, WRITE)
             if (r["reading"], kind(r)) == ("solo", "diff")}  # fmt: skip
    folder, differs = results(out, WRITE) / "branches", 0
    with attach(loaded.model, BranchSpec(), init_seed=0) as attachment:
        for c in (0, 4):
            piece = f"{MAIN}/c{c}/p{c % 5 + 1}"
            branch = found[world.asked(piece, "solo", "diff")[0], "write"]["branch_id"]
            attachment.use(store.load_tensors(folder / branch))
            for condition, owner in (("write", piece), ("wrong", world.neighbour(piece))):
                for question in world.asked(owner, "solo", "diff"):
                    row = found[question, condition]
                    assert row["branch_id"] == branch
                    text = world.text(question, "solo", condition)
                    again = lm.generate_one(
                        loaded.model,
                        lm.user_prompt_ids(loaded.tokenizer, text),
                        question_id=question,
                        group=lm.QuestionGroup("solo", condition, "diff", branch),
                        stop_ids=stops,
                        counters=lm.Counters(),
                        phase="judgement",
                    )
                    assert list(again.token_ids) == row["output_token_ids"]
                    other = found[question, "wrong" if condition == "write" else "write"]
                    differs += other["output_token_ids"] != row["output_token_ids"]
    assert differs > 10  # 두 조건의 답이 원래 다르다. 뒤바뀌었으면 위에서 걸린다


# 누적 판독의 (판독, 종류, 조건) 여섯. context마다 가지 하나에 묻는다.
SNAPSHOT_GROUPS = {
    ("v5", "diff", "write"), ("v5", "diff", "wrong"), ("v5", "hop2", "write"),
    ("v5", "hop2", "wrong"), ("v6", "revise", "write"), ("v6", "keep", "write"),
}  # fmt: skip


def test_the_cumulative_answers_come_from_the_snapshot_they_name(full):
    """context 여덟의 묶음마다 앞의 여덟 문항을, 행에 적힌 가지의 저장한 텐서로 다시 낸다.

    실행기의 첫 묶음과 같은 여덟이라 padding까지 같고 token이 그대로 나와야 한다. 같은 문항을 틀린
    상태(`write`는 같은 context의 앞 snapshot, `wrong`은 자기 context의 v5)에서 내면 답이 달라진다.
    """
    place, out = full
    world = World(place.worlds / MAIN)
    loaded = lm.load_base(place.tiny)
    folder = results(out, WRITE) / "branches"
    named = {where: meta["branch_id"] for where, meta in places(branch_metas(out, WRITE)).items()}
    asked = defaultdict(list)
    for row in answers(out, WRITE):
        if row["reading"] != "solo":
            assert row["not_generated"] is None
            asked[row["branch_id"], (row["reading"], kind(row), row["condition"])].append(row)
    written = defaultdict(set)
    for branch, group in asked:
        written[group].add(ids.parse_branch_id(branch).context)
    assert dict(written) == dict.fromkeys(SNAPSHOT_GROUPS, set(world.contexts))
    assert len(world.contexts) == 8 and len(asked) == 48

    def different(chosen: list[dict], group: tuple, branch: str) -> list[str]:
        """`branch`의 텐서를 끼우고 다시 낸 답이 행의 답과 다른 질문."""
        reading, what, condition = group
        attachment.use(store.load_tensors(folder / branch))
        items = [
            (q, lm.user_prompt_ids(loaded.tokenizer, world.text(q, reading, condition)))
            for q in (row["question_id"] for row in chosen)
        ]
        again = lm.generate_batch(
            loaded.model, items, group=lm.QuestionGroup(reading, condition, what, branch),
            batch_size=8, pad_id=loaded.pad_token_id, stop_ids=loaded.stop_token_ids,
            counters=lm.Counters(), phase="judgement",
        )  # fmt: skip
        return [
            row["question_id"] for row in chosen
            if list(again[row["question_id"]].token_ids) != row["output_token_ids"]
        ]  # fmt: skip

    moved = Counter()
    with attach(loaded.model, BranchSpec(), init_seed=0) as attachment:
        for (branch, group), found in asked.items():
            chosen = sorted(found, key=lambda row: row["question_id"])[:8]
            assert len(chosen) >= 5
            assert different(chosen, group, branch) == [], (branch, group)
            (context,) = {ids.parse_question_id(row["question_id"]).context for row in chosen}
            reading = group[0]
            if group[2] == "write":
                reading = {"v5": "v4", "v6": "v5"}[reading]
            assert (elsewhere := named[context, reading]) != branch
            moved[group] += len(different(chosen, group, elsewhere))
    assert set(+moved) == SNAPSHOT_GROUPS, moved


def test_the_tensors_that_are_stored(full):
    """세계 하나와 k 하나에 56개: 누적 48과, context c의 조각 (c mod 5) + 1의 조각 직후 8."""
    _, out = full
    folder = results(out, WRITE) / "branches"
    stored, only_meta = set(), 0
    for name, meta in branch_metas(out, WRITE).items():
        one = ids.parse_branch_id(meta["branch_id"])
        assert name == meta["branch_id"]
        if (folder / name / "branch.safetensors").is_file():
            stored.add((ids.parse_context_id(one.context)[1], one.reading))
            assert meta["restore_check"]["passed"] is True
        else:
            only_meta += 1
            assert meta["restore_check"] is None
            assert [p.name for p in (folder / name).iterdir()] == ["meta.json"]
    assert stored == {
        *((c, f"v{n}") for c in range(8) for n in range(1, 7)),
        *((c, f"solo-p{c % 5 + 1}") for c in range(8)),
    }
    assert (len(stored), only_meta) == (56, 32)
    measured = {r["branch_id"] for r in rows.read_rows(
        results(out, WRITE) / "general_text.jsonl", "general_text")}  # fmt: skip
    readings = Counter(ids.parse_branch_id(b).reading[:2] for b in measured)
    assert readings == {"so": 8, "v5": 8}


def test_the_recall_of_every_piece_before_and_after(full):
    _, out = full
    found = rows.read_rows(results(out, WRITE) / "recall.jsonl", "recall")
    assert Counter(row["phase"] for row in found) == {"before": 40, "after": 40}
    losses = {(row["piece_id"], row["phase"]): row["loss"] for row in found}
    pieces = {piece for piece, _ in losses}
    assert len(pieces) == 40
    assert not [piece for piece in pieces if losses[piece, "before"] == losses[piece, "after"]]


# --- 줄인 세계: 묶음과 발산 --------------------------------------------------------------------


class Recorded:
    """`Runner`로 shard들을 돌면서 모델에 들어간 것을 모은다."""

    def __init__(self, place: Place, settings: Path, out: Path, names, *, skip=0, broken=()):
        self.out, self.outcomes = out, {}
        self.prompts: dict[tuple, list[int]] = {}  # (질문, 판독, 조건) -> 입력 token
        self.chunks = defaultdict(list)  # 질문 군 -> 묶음마다의 질문 id들
        self.shapes = defaultdict(set)  # 질문 군 -> (묶음의 크기, mask를 줬는가)
        self.group, self.asked = None, {}
        runner = shards.Runner(
            settings=settings, out=out, worlds_dir=place.worlds, general_text=place.text,
            base_dirs={"s135": str(place.tiny)}, skip=skip,
        )  # fmt: skip
        runner.load("s135")
        runner.loaded.model.register_forward_pre_hook(self._forward, with_kwargs=True)
        self.pad = runner.loaded.pad_token_id
        world = runner.world(MAIN)
        targets = {(tuple(runner.encode(world.pieces[p])), start): p for p, start in broken}
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(lm, "generate_one", self._one(lm.generate_one))
            patch.setattr(lm, "generate_batch", self._batch(lm.generate_batch))
            patch.setattr(shards, "write_steps", self._write(shards.write_steps, targets))
            for name in names:
                self.outcomes[name] = runner.run(name)

    def _forward(self, model, arguments, kwargs) -> None:
        if self.group is None:
            return
        tokens = kwargs["input_ids"]
        self.shapes[self.group].add((len(tokens), kwargs.get("attention_mask") is not None))
        if tokens.shape[1] > 1:  # 이어 쓰기가 아니라 입력이다
            inputs = [tuple(t for t in row if t != self.pad) for row in tokens.tolist()]
            self.chunks[self.group].append([self.asked[one] for one in inputs])

    def _note(self, group, items) -> None:
        self.group, self.asked = group, {tuple(prompt): q for q, prompt in items}
        for question, prompt in items:
            self.prompts[question, group.reading, group.condition] = list(prompt)

    def _one(self, original):
        def call(model, prompt, *, question_id, group, **more):
            self._note(group, [(question_id, prompt)])
            try:
                return original(model, prompt, question_id=question_id, group=group, **more)
            finally:
                self.group = None

        return call

    def _batch(self, original):
        def call(model, items, *, group, **more):
            self._note(group, items)
            try:
                return original(model, items, group=group, **more)
            finally:
                self.group = None

        return call

    @staticmethod
    def _write(original, targets):
        """`broken`의 조각에서는 η가 fp32를 넘어 갱신이 유한하지 않다. 발산은 원래 코드가 찾는다."""

        def call(model, attachment, state, tokens, k, eta, **more):
            fresh = all(not b.any() for _, b in state.values())
            if (tuple(tokens), "solo" if fresh else "v") in targets:
                eta = 1e39
            return original(model, attachment, state, tokens, k, eta, **more)

        return call

    def rows(self, name: str) -> dict[tuple, dict]:
        return {(r["question_id"], r["reading"], r["condition"]): r
                for r in answers(self.out, name)}  # fmt: skip


@pytest.fixture(scope="module")
def small(tmp_path_factory) -> tuple[Place, Path]:
    keep_memory()
    place = Place(tmp_path_factory.mktemp("small"), PAIR)
    return place, place.settings("settings")


@pytest.fixture(scope="module")
def whole(small, tmp_path_factory) -> Recorded:
    out = tmp_path_factory.mktemp("whole") / "run"
    return Recorded(*small, out, [TEXT, CONTROL, WRITE])


# c0의 조각 1은 일반 글을 재고 저장하는 조각 직후 가지다. c4의 누적은 조각 3에서 발산한다.
BROKEN = ((f"{MAIN}/c0/p1", "solo"), (f"{MAIN}/c4/p3", "v"))


@pytest.fixture(scope="module")
def diverged(small, tmp_path_factory) -> Recorded:
    """c0의 조각 1을 빈 가지에 쓸 때(조각 직후와 누적의 v1)와, c4의 누적 v3에서 발산한다."""
    out = tmp_path_factory.mktemp("diverged") / "run"
    return Recorded(*small, out, [WRITE], broken=BROKEN)


def test_the_main_questions_have_no_batch_and_no_padding(whole):
    main = [group for group in whole.shapes if group.is_main]
    assert {group.condition for group in main} == set(ids.CONDITIONS)
    for group in main:
        assert whole.shapes[group] == {(1, False)}
        assert {len(chunk) for chunk in whole.chunks[group]} == {1}
    assert sum(len(whole.chunks[group]) for group in main) == 4 * 200


def test_the_auxiliary_batches_are_in_the_order_of_the_question_ids(small, whole):
    world = World(small[0].worlds / MAIN)
    groups = [group for group in whole.chunks if not group.is_main]
    # base 셋, ctx 여섯, 가지마다: 조각 직후 10개는 셋(write 둘, wrong 하나), v5 둘은 넷, v6 둘은 둘
    assert len(groups) == 2 + 6 + 10 * 3 + 2 * 4 + 2 * 2
    for group in groups:
        chunks = whole.chunks[group]
        asked = [question for chunk in chunks for question in chunk]
        assert asked == sorted(asked) and len(set(asked)) == len(asked)
        assert {len(chunk) for chunk in chunks[:-1]} <= {8} and 1 <= len(chunks[-1]) <= 8
        assert {question.rpartition("/")[2] for question in asked} == {group.kind}
        assert set(asked) <= set(world.asked_everywhere(group.reading, group.kind))
    assert any(shape == (8, True) for group in groups for shape in whole.shapes[group])


def test_the_four_conditions_get_the_same_question(small, whole):
    """`base`, `write`, `wrong`의 입력 token이 같고, `ctx`에는 `write`가 쓴 조각의 글이 그대로 든다."""
    world = World(small[0].worlds / MAIN)
    text = lm.load_base(small[0].tiny).tokenizer.decode
    metas = branch_metas(whole.out, WRITE)
    written = whole.rows(WRITE)
    by_text = {}  # base는 본문이 같은 질문에 한 번만 답한다
    for (question, _, condition), prompt in whole.prompts.items():
        if condition == "base":
            by_text[world.questions[question]["text"]] = prompt
    seen = Counter()
    for (question, reading, condition), prompt in whole.prompts.items():
        plain = by_text[world.questions[question]["text"]]
        if condition != "ctx":
            assert prompt == plain
            seen[condition] += 1
            continue
        pieces = metas[written[question, reading, "write"]["branch_id"]]["source_root_ids"]
        notes = "\n\n".join(world.pieces[piece] for piece in pieces)
        ask = f"{bank.INSTRUCTION}\n{world.questions[question]['text']}"
        assert text(plain).count(ask) == 1
        assert text(prompt) == text(plain).replace(ask, f"{bank.NOTES}\n{notes}\n\n{ask}")
        seen[condition] += 1
    assert seen == {"base": 450, "ctx": 710, "write": 710, "wrong": 470}


def test_the_cumulative_branch_starts_like_the_first_piece(whole):
    """c0의 조각 직후 조각 1과 누적 v1은 같은 빈 가지에서 같은 조각을 쓴 것이다."""
    folder = results(whole.out, WRITE) / "branches"
    metas = places(branch_metas(whole.out, WRITE))
    one, two = (
        store.load_tensors(folder / metas[f"{MAIN}/c0", reading]["branch_id"])
        for reading in ("solo-p1", "v1")
    )
    for path in one:
        assert all(torch.equal(a, b) for a, b in zip(one[path], two[path]))
        assert one[path][1].any()


def test_leaving_out_the_same_surface_does_not_move_the_other_batches(small, whole, tmp_path):
    left = Recorded(*small, tmp_path / "run", [WRITE], skip=2)
    assert left.outcomes[WRITE].status == "OK"
    assert {g.kind for g in left.chunks} == {"diff", "hop2", "revise", "keep"}
    for group, chunks in left.chunks.items():
        assert chunks == whole.chunks[group]
    kept = left.rows(WRITE)
    assert len(kept) == 2 * 2920 // 8 and kept.items() <= whole.rows(WRITE).items()
    record = counts(left.out, WRITE)
    assert record["not_run"] == ["누적 판독의 틀린 조각", "같은 표면"]
    # 쓰기와 가지의 저장은 그대로다.
    assert record["done"]["write_steps"] == counts(whole.out, WRITE)["done"]["write_steps"] == 22
    assert branch_metas(left.out, WRITE) == branch_metas(whole.out, WRITE)


def test_a_branch_that_diverged_is_not_asked(diverged):
    assert diverged.outcomes[WRITE].status == "OK"  # 발산은 유효한 결과다
    metas = places(branch_metas(diverged.out, WRITE))
    first, second = f"{MAIN}/c0", f"{MAIN}/c4"
    # 만든 snapshot만 있다. 뒤 번호는 없다.
    snapshots = {place for place in metas if place[1].startswith("v")}
    assert snapshots == {(first, "v1"), (second, "v1"), (second, "v2"), (second, "v3")}
    broken = {place for place, meta in metas.items() if meta["diverged"]}
    assert broken == {(first, "solo-p1"), (first, "v1"), (second, "v3")}
    assert len(metas) == 10 + 4

    found = diverged.rows(WRITE)
    missing = Counter()
    for (question, reading, condition), row in found.items():
        branch = ids.parse_branch_id(row["branch_id"])
        dead = reading in ("v5", "v6") or (branch.context, branch.reading) == (first, "solo-p1")
        assert row["not_generated"] == ("diverged-write" if dead else None)
        assert dead == (row["output"] is None)
        missing[reading, condition] += dead
    assert missing == {
        ("solo", "write"): 42, ("solo", "wrong"): 22, ("v5", "write"): 250, ("v5", "wrong"): 250,
        ("v6", "write"): 40,
    }  # fmt: skip
    texts = rows.read_rows(results(diverged.out, WRITE) / "general_text.jsonl", "general_text")
    (measured,) = {row["branch_id"] for row in texts}
    assert measured == metas[second, "solo-p5"]["branch_id"]


def test_what_was_not_done_is_counted_apart(diverged, whole):
    record = counts(diverged.out, WRITE)
    assert record["planned"] == counts(whole.out, WRITE)["planned"]
    assert record["not_done"] == {
        "write_steps": 5 + 3,  # c0의 v2 ~ v6, c4의 v4 ~ v6
        "generations": 42 + 22 + 500 + 40,
        "general_text": 3 * 32,  # c0의 조각 직후와 누적 v5, c4의 v5
        "restore_check": 2 * (1 + 2 + 8),  # 조각 직후 하나, 누적의 v1과 v3, 만들지 않은 여덟
        "reconstruction": 1,
    }
    total = Counter(record["done"]) + Counter(record["not_done"])
    assert total == Counter(record["planned"])


def test_a_diverged_branch_does_not_change_the_others(diverged, whole):
    ran = {key: row for key, row in diverged.rows(WRITE).items()
           if row["not_generated"] is None}  # fmt: skip
    assert len(ran) == 1180 - 604 and ran.items() <= whole.rows(WRITE).items()
    assert diverged.chunks and all(
        chunks == whole.chunks[group] for group, chunks in diverged.chunks.items()
    )


def test_the_judge_counts_the_diverged_branches(full, tmp_path):
    """발산한 조각 직후 가지 하나. 그 가지의 질문은 `write` 20개, 이웃의 `wrong` 20개가 형식 실패다.

    채점은 등록한 구성의 세계만 받으므로 줄이지 않은 세계의 write shard를 다시 돈다. 누적도 두 context에서
    발산해, 만들지 않은 snapshot의 질문이 「생성하지 않음」으로 적혀 있다. 실행기가 적는 모양 그대로다.
    """
    keep_memory()
    place, once = full
    path = place.root / "settings/settings.json"
    diverged = Recorded(place, path, tmp_path / "diverged", [WRITE], broken=BROKEN)
    assert diverged.outcomes[WRITE].status == "OK"
    out = tmp_path / "judge"
    control = tmp_path / "control"
    for name in (TEXT, CONTROL):
        shutil.copytree(once / name, control / name)
    argv = ["judge", "--settings", path, "--worlds-dir", place.worlds, "--general-text", place.text,
            "--calibration", path.parent / "calibration.json", "--out", out, control,
            diverged.out]  # fmt: skip
    assert judge_command.main(list(map(str, argv))) == 0
    (cell,) = json.loads((out / "result.json").read_bytes())["cells"]
    branch = places(branch_metas(diverged.out, WRITE))[f"{MAIN}/c0", "solo-p1"]["branch_id"]
    assert cell["problems"] == []
    assert cell["branches"]["diverged_ids"] == [branch] and cell["branches"]["diverged"] == 1
    assert (cell["branches"]["planned"], cell["branches"]["unseen"]) == (40, 0)
    assert cell["ppl"]["left_out"]["diverged"] == [branch] and cell["ppl"]["averaged"] == 7
    assert cell["pairs"] == 20
    skipped = Counter(row["condition"] for row in answers(diverged.out, WRITE)
                      if row["not_generated"] and kind(row) == "diff")  # fmt: skip
    # 누적 v5: 발산한 두 context의 write 100개씩과, 그 이웃의 wrong 100개씩
    assert skipped == {"write": 20 + 200, "wrong": 20 + 200}


def test_a_calibration_shard_asks_only_the_main_questions(tmp_path):
    """보정: write와 다른 표면만. wrong, 누적, 조각의 재현, 텐서의 저장이 없다."""
    place = Place(tmp_path / "place", PAIR)
    assert command.main(place.argv("settings", tmp_path / "set", "--phase", "calibration")) == 0
    name = f"spk1_s135_{CAL}_write_k3_eta1"
    runner = shards.Runner(
        settings=tmp_path / "set/settings-calibration.json", out=tmp_path / "run",
        worlds_dir=place.worlds, general_text=place.text, base_dirs={"s135": str(place.tiny)},
    )  # fmt: skip
    assert runner.run(name).status == "OK"
    found = answers(tmp_path / "run", name)
    assert {(r["reading"], kind(r), r["condition"]) for r in found} == {("solo", "diff", "write")}
    assert len(found) == 200
    metas = branch_metas(tmp_path / "run", name)
    assert len(metas) == 10 and {m["init_seed"] for m in metas.values()} == {100}
    assert {m["restore_check"] for m in metas.values()} == {None}
    assert not list((tmp_path / "run").rglob("*.safetensors"))
    assert not list((tmp_path / "run").rglob("recall.jsonl"))
    record = counts(tmp_path / "run", name)
    assert record["planned"] == record["done"] == {
        "write_steps": 30, "generations": 200, "general_text": 128, "function_check": 2,
    }  # fmt: skip


def test_a_function_check_that_fails_makes_the_shard_invalid(small, tmp_path, monkeypatch):
    place, path = small
    monkeypatch.setattr(shards, "function_preservation", lambda *_: (False, 3))
    runner = shards.Runner(
        settings=path, out=tmp_path / "run", worlds_dir=place.worlds, general_text=place.text,
        base_dirs={"s135": str(place.tiny)},
    )  # fmt: skip
    outcome = runner.run(TEXT)
    assert (outcome.status, outcome.reason) == ("INVALID", "함수 보존 점검이 실패했다")
    assert shard.shard_problems(tmp_path / "run" / TEXT)


# --- 재는 쪽의 유한하지 않은 값 --------------------------------------------------------------


def canned(patch: pytest.MonkeyPatch, spoiled=(), nll=lambda window: 700.0) -> None:
    """모델에 묻는 자리를 정해 둔 답으로 바꾼다. `spoiled`는 첫 답 자리가 유한하지 않은
    (질문, 판독, 조건)이고, `nll`은 일반 글 구간마다의 NLL 합이다."""
    flat = {value: {"lower": -3.0, "capital": -4.0} for value in rows.VALUES}

    def one(model, prompt, *, question_id, group, stop_ids, counters, phase, **_):
        counters.add(phase, group.category, questions=1, generate_calls=1, forward_calls=1)
        finite = (question_id, group.reading, group.condition) not in spoiled
        return lm.Generation(question_id, (stop_ids[0],), "eos", finite, flat)

    def batch(model, items, *, batch_size, pad_id, **more):
        return {q: one(model, prompt, question_id=q, **more) for q, prompt in items}

    def window(model, tokens, *, counters, phase):
        counters.add(phase, "general-text", forward_calls=1)
        window.number += 1
        return nll((window.number - 1) % 32), 255

    window.number = 0
    patch.setattr(lm, "generate_one", one)
    patch.setattr(lm, "generate_batch", batch)
    patch.setattr(lm, "window_nll", window)


def ran_once(small, out: Path, name: str) -> shard.Outcome:
    place, path = small
    runner = shards.Runner(
        settings=path, out=out, worlds_dir=place.worlds, general_text=place.text,
        base_dirs={"s135": str(place.tiny)},
    )  # fmt: skip
    return runner.run(name)


def judged_rows(control=(), texts=None) -> tuple[int, list[str]]:
    """그 행들을 읽은 판정의 (순서, 까닭). 쓰기의 행이 없으므로 순서 1이 아니면 순서 2(표본)다."""
    source = cell.WorldInput(score.World(real_world(MAIN)), 0, "0" * 12, control=control)
    observed = cell.observe(cell.CellInput(cell.Cell("s135", 1), [source], empty_text=texts))
    found = rules.judge_cell(observed)
    return found["order"], found["problems"]


EMPTY = "빈 가지의 일반 글 perplexity가 유한하지 않다"
# exp가 float64를 넘는 곳은 token마다의 평균 NLL 709.7827…이다. 구간의 합은 255 token의 것이다.
TEXTS = {
    "every window": (lambda window: 700.0, True),
    "one window is not a number": (lambda window: float("nan") if window == 31 else 700.0, False),
    "one window is infinite": (lambda window: float("inf") if window == 0 else 700.0, False),
    "just inside the range": (lambda window: 709.78 * 255, True),
    "just outside the range": (lambda window: 709.79 * 255, False),
    "one large window": (lambda window: 1e300 if window == 5 else 0.0, False),
}


@pytest.mark.parametrize("name", TEXTS)
def test_the_text_of_the_empty_branch_is_invalid_when_the_judgement_would_say_so(
    name, small, tmp_path, monkeypatch
):
    nll, good = TEXTS[name]
    canned(monkeypatch, nll=nll)
    outcome = ran_once(small, tmp_path / "run", TEXT)
    assert (outcome.status, outcome.reason) == (("OK", None) if good else ("INVALID", EMPTY))
    # 행과 수의 기록이 남아 있다. 그 행을 읽은 판정이 같은 말을 한다.
    path = results(tmp_path / "run", TEXT) / "general_text.jsonl"
    assert path.is_file()
    texts = rows.read_rows(path, "general_text")
    assert len(texts) == 32 and counts(tmp_path / "run", TEXT)["done"]["general_text"] == 32
    assert judged_rows(texts=texts) == ((2, []) if good else (1, [EMPTY]))


NOT_FINITE = "의 본 판정 생성 {}개에서 첫 답 자리 logit이 유한하지 않다"
# (판독, 종류, 조건) -> 유한하지 않은 생성의 수, 그리고 닫힌 까닭들. 비어 있으면 OK다.
SPOILED_ANSWERS = {
    "none": ({}, []),
    "one of base": ({("solo", "diff", "base"): 1}, [f"{MAIN}: base" + NOT_FINITE.format(1)]),
    "three of ctx": ({("solo", "diff", "ctx"): 3}, [f"{MAIN}: ctx" + NOT_FINITE.format(3)]),
    "both": (
        {("solo", "diff", "base"): 200, ("solo", "diff", "ctx"): 2},
        [f"{MAIN}: base" + NOT_FINITE.format(200), f"{MAIN}: ctx" + NOT_FINITE.format(2)],
    ),
    "only the auxiliary readings": (
        {("solo", "same", "base"): 5, ("solo", "same", "ctx"): 5, ("v5", "hop2", "base"): 5,
         ("v5", "diff", "ctx"): 200, ("solo", "hop2", "ctx"): 5}, [],
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", SPOILED_ANSWERS)
def test_the_control_is_invalid_when_the_judgement_would_say_so(name, small, tmp_path, monkeypatch):
    chosen, why = SPOILED_ANSWERS[name]
    world = World(small[0].worlds / MAIN)
    spoiled = {
        (question, reading, condition)
        for (reading, what, condition), number in chosen.items()
        for question in world.asked_everywhere(reading, what)[:number]
    }
    canned(monkeypatch, spoiled)
    outcome = ran_once(small, tmp_path / "run", CONTROL)
    expected = ("INVALID", "; ".join(why)) if why else ("OK", None)
    assert (outcome.status, outcome.reason) == expected
    # 물을 것을 모두 묻고 닫는다.
    assert (results(tmp_path / "run", CONTROL) / "answers" / f"{CONTROL}.jsonl").is_file()
    found = answers(tmp_path / "run", CONTROL)
    assert len(found) == 450 + 710
    assert sum(not row["first_logits_finite"] for row in found) == len(spoiled)
    assert judged_rows(control=found) == ((1, why) if why else (2, []))


def test_a_written_branch_with_values_that_are_not_finite_is_a_result(
    small, tmp_path, monkeypatch
):
    world = World(small[0].worlds / MAIN)
    everything = {
        (question, "solo", condition)
        for question in world.asked_everywhere("solo", "diff")
        for condition in ("write", "wrong")
    }
    canned(monkeypatch, everything, nll=lambda window: float("nan"))
    outcome = ran_once(small, tmp_path / "run", WRITE)
    assert (outcome.status, outcome.reason) == ("OK", None)
    texts = rows.read_rows(results(tmp_path / "run", WRITE) / "general_text.jsonl", "general_text")
    assert texts and all(row["nll_sum_nonfinite"] for row in texts)
    spoiled = [row for row in answers(tmp_path / "run", WRITE) if not row["first_logits_finite"]]
    assert len(spoiled) == 400


def _left_out(original, body, group, questions) -> int:
    return 0


def _asked_once_more(original, body, group, questions) -> int:
    """질문 하나를 한 번 더 낸다. 행은 하나만 남아 답 파일은 그대로다."""
    found = original(body, group, questions)
    rows_before = list(body.answers)
    original(body, group, questions[:1])
    body.answers = rows_before
    return found


@pytest.mark.parametrize("change, done", [(_left_out, 1180 - 25), (_asked_once_more, 1180 + 1)])
def test_a_shard_that_did_not_do_what_was_planned_is_invalid(
    change, done, small, tmp_path, monkeypatch
):
    """계획은 그대로 두고 한 일을 바꾼다: c0의 누적 v5의 2-hop 25문항에서 하나도 묻지 않거나, 한 번 더 묻는다."""
    place, path = small
    original, target = shards.Body.ask, []

    def ask(body, group, questions):
        if not target and (group.reading, group.kind, group.condition) == ("v5", "hop2", "write"):
            target.append(len(questions))
            return change(original, body, group, questions)
        return original(body, group, questions)

    monkeypatch.setattr(shards.Body, "ask", ask)
    runner = shards.Runner(
        settings=path, out=tmp_path / "run", worlds_dir=place.worlds, general_text=place.text,
        base_dirs={"s135": str(place.tiny)},
    )  # fmt: skip
    outcome = runner.run(WRITE)
    assert target == [25] and outcome.status == "INVALID"
    record = counts(tmp_path / "run", WRITE)
    assert record["planned"]["generations"] == 1180 and record["done"]["generations"] == done
    assert outcome.reason.startswith("계획한 수와 다르다: ")
    planned, _, actual = outcome.reason.partition(" != ")
    assert "'generations': 1180" in planned and f"'generations': {done}" in actual
    closed = runtime.read_done(tmp_path / "run" / WRITE)
    assert (closed["status"], closed["reason"]) == ("INVALID", outcome.reason)
    assert "counts.json" in closed["outputs"]
    assert shard.shard_problems(tmp_path / "run" / WRITE)

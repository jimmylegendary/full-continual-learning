"""기반 선택 실험의 BS-1(천장)과 BS-2(바닥): 문항, 모델에 준 글, 무관한 조각, 채점, 합과 구간.

세계는 시험용 tokenizer(`python -m tests.p0.tiny_model --world-names`와 같은 것)로 실제 생성기가 만든 dev의
처음 두 세계다. 모델 자리에는 답과 점수를 손으로 정한 `ScriptedBackend`를 실제 어댑터와 실제 채점에 끼운다.
기대값은 손으로 센 것이다. 실제 가중치, 실제 tokenizer로 만든 세계, GPU는 NOT RUN이다.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from functools import partial
from types import SimpleNamespace

import pytest

from experiments.p0.spike import reading, registry, report, stats, worlds
from experiments.p0.spike.plan import Child
from experiments.p0.spike.records import read_json
from fcl.bench.data.replay import AmbiguousAnswer, ReplayError
from fcl.contracts import files, scoring
from fcl.contracts.adapter import Answer, BackendSpec
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import FormatError
from fcl.contracts.meter import MeterRecorder
from fcl.contracts.prompt import render_prompt
from fcl.contracts.scoring import Prediction, choice_pmi_pick
from tests.p0 import tiny_model
from tests.p0.runtime_doubles import REVISION
from tests.p0.test_arms_prompt import ScriptedBackend

TYPES = ("recall", "combine", "revise", "transfer")
SEEDS = (1000000, 1000001)
MODES = ("gen", "choice-pmi")


# --- 세계 ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def small_out(tmp_path_factory):
    """줄인 실행의 세계 둘을 마련한 결과 폴더."""
    folder = tmp_path_factory.mktemp("spike-worlds")
    tiny_model.build_tiny_tokenizer(
        tiny_model.world_corpus(), folder / "tokenizer", tiny_model.WORLD_VOCAB_SIZE
    )
    assert worlds.prepare(folder / "tokenizer", folder / "out", small=True)
    return folder / "out"


@pytest.fixture(scope="session")
def small(small_out):
    """세계마다 종류별 문항 하나."""
    return worlds.read_worlds(small_out)


@pytest.fixture(scope="session")
def full(small_out, small):
    """같은 두 세계에서 줄이지 않은 실행처럼 종류마다 다섯을 고른 것."""
    return [
        worlds.World(
            world.folder,
            {
                "seed": world.seed,
                "world_hash": world.world_hash,
                "item_ids": worlds.choose_items(list(world.items.values()), 5, world.seed),
            },
        )
        for world in small
    ]


def test_the_worlds_file_names_the_seeds_the_hashes_and_the_items(small_out):
    record = read_json(small_out / "worlds.json")
    assert (record["split"], record["rendering"], record["tier"]) == ("dev", "obs", "in")
    assert record["reason"] is None
    assert [row["seed"] for row in record["worlds"]] == list(SEEDS)
    for row in record["worlds"]:
        folder = small_out / "worlds" / str(row["seed"])
        assert row["world_hash"] == files.world_hash(folder)
        assert set(row["item_ids"]) == set(TYPES)
        by_id = {item.item_id: item for item in files.read_items(folder / files.ITEMS_FILE)}
        for kind, (item_id,) in row["item_ids"].items():
            assert item_id == min(
                i.item_id for i in by_id.values() if i.type == kind and "obs/in" in i.valid_cells
            )


def test_the_full_run_uses_ten_worlds_and_five_items_of_each_type():
    assert worlds.world_seeds(small=False) == tuple(range(1000000, 1000010))
    assert worlds.world_seeds(small=True) == SEEDS
    assert (worlds.items_per_type(False), worlds.items_per_type(True)) == (5, 1)


def test_five_items_of_each_type_in_the_order_of_the_cell_and_no_unknown_one(full):
    for world in full:
        chosen = world.chosen()
        assert Counter(item.type for item in chosen) == dict.fromkeys(TYPES, 5)
        assert not [item for item in chosen if item.type == "unknown"]
        assert all("obs/in" in item.valid_cells for item in chosen)
        for kind in TYPES:
            every = sorted(
                item.item_id
                for item in world.items.values()
                if item.type == kind and "obs/in" in item.valid_cells
            )
            assert [item.item_id for item in chosen if item.type == kind] == every[:5]
        first = world.chosen(first_only=True)
        assert [item.item_id for item in first] == [chosen[at].item_id for at in (0, 5, 10, 15)]


def test_too_few_items_of_one_type_stop_the_run_and_are_not_filled(small):
    items = list(small[0].items.values())
    combine = [i for i in items if i.type == "combine" and "obs/in" in i.valid_cells]
    assert len(combine) >= 5
    left = [item for item in items if item not in combine] + combine[:4]
    with pytest.raises(worlds.MaterialError) as caught:
        worlds.choose_items(left, 5, 1000000)
    assert "world 1000000" in str(caught.value) and "combine 4/5" in str(caught.value)
    assert "recall" not in str(caught.value)


def test_a_failed_world_leaves_only_the_reason(small_out, tmp_path, monkeypatch):
    def broken(materials, seed, counter, folder):
        folder.mkdir(parents=True)
        (folder / "half").write_text("x")
        raise ValueError("no names left")

    monkeypatch.setattr(worlds.writer, "generate", broken)
    assert not worlds.prepare(small_out.parent / "tokenizer", tmp_path, small=True)
    assert [path.name for path in tmp_path.iterdir()] == ["worlds.json"]
    record = read_json(tmp_path / "worlds.json")
    assert record["worlds"] == []
    assert record["reason"]["name"] == "ValueError"
    assert "1000000" in record["reason"]["text"] and "no names left" in record["reason"]["text"]


def test_a_changed_world_is_not_opened(small_out, small):
    row = {"seed": small[0].seed, "world_hash": "0" * 64, "item_ids": small[0].item_ids}
    with pytest.raises(worlds.MaterialError, match="1000000"):
        worlds.World(small[0].folder, row)


# --- 재기: 대역 ----------------------------------------------------------------------


class Knowing(ScriptedBackend):
    """물음마다 답을 아는 대역. `answers`는 물음의 글 → 답이고 choice-pmi에서도 그 답을 고른다."""

    answers: dict = {}

    def _answer(self, prompt):
        return self.answers[prompt.split("Question: ")[1].split("\n")[0]]

    def generate(self, prompt, *, max_new_tokens, retry_index=0):
        self.replies = [self._answer(prompt)]
        return super().generate(prompt, max_new_tokens=max_new_tokens, retry_index=retry_index)

    def loglik(self, context, continuations):
        given = [-1.0] * 5
        if context != "Answer:":
            answer = self._answer(context)
            given = [0.0 if text.strip() == answer else -9.0 for text in continuations]
        self.scores = given, given
        return super().loglik(context, continuations)


class Context:
    """`child.Context`의 자리."""

    def __init__(self, given, name, make=ScriptedBackend, served_w=8192, **behaviour):
        self.worlds, self.child = given, Child.from_name("m0", name)
        self.small, self.rows = False, []
        self._make, self._served_w, self._behaviour = make, served_w, behaviour

    def open(self, dtype):
        assert dtype == "float32"
        clock = SegmentClock("spike-test")
        self.meter = MeterRecorder(clock, self.rows.append)
        clock.open("task", "in")
        spec = BackendSpec("test/model", REVISION, "cpu", dtype, self._served_w)
        self.backend = self._make(spec, self.meter, **self._behaviour)
        return self.backend


def measure(given, name, make=ScriptedBackend, **behaviour):
    context = Context(given, name, make, **behaviour)
    return registry.ITEMS[context.child.item].measure(context), context


def knowing(given):
    """고른 문항의 답을 모두 아는 대역. 물음의 글이 같은 두 문항은 답도 같아야 한다."""
    pairs = {(i.question, i.gold_by_cell["obs/in"]) for world in given for i in world.chosen()}
    answers = dict(pairs)
    assert len(answers) == len(pairs)
    return type("KnowingThese", (Knowing,), {"answers": answers})


def prompt_of(text, question):
    """손으로 적은 생성 틀. 근거 글이 없으면 물음부터다."""
    body = (
        f"Question: {question}\n"
        "If the information does not say, answer exactly: not stated.\n"
        "Answer:"
    )
    return f"{text}\n{body}" if text else body


def calls_of(value, line, mode=None):
    return [c for c in value["scored_calls"] if c["line"] == line and mode in (None, c["mode"])]


def results_of(parts, labels=("m0",)):
    run = {
        "models": [{"label": label} for label in labels],
        "arguments": {"rehearsal": True, "small": True},
        "code": {"dirty": False},
    }
    found = {}
    for (label, name), value in parts.items():
        stage, item, _ = name.split(".", 2)
        ok = not isinstance(value, str)
        found[label, name] = {
            "stage": stage, "item": item, "outcome": "ok" if ok else value,
            "reason": None if ok else {"kind": "exit", "exit_code": 3},
            "value": value if ok else None, "weights_origin": "random-init",
        }  # fmt: skip
    return report.Results(run, found, {})


def rows_of(body, label="m0", **wanted):
    return [
        row
        for row in body["models"][label]["rows"]
        if all(row[name] == value for name, value in wanted.items())
    ]


# --- BS-1 ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def ceiling(full):
    return measure(full, "long.BS-1.all", knowing(full))


def test_the_model_reads_only_the_evidence_of_the_item(full, ceiling):
    """받은 글을 세계의 파일에서 따로 만든 것과 견준다."""
    expected = []
    for world in full:
        for name in ("evidence", "evidence-min"):
            asked = []
            for item in world.chosen():
                stored = files.read_oracle_ctx(world.folder / files.oracle_ctx_file(item.item_id))
                if item.type == "revise":
                    asked.append((item, stored["obs"]["conflict" if name == "evidence" else "min"]))
                elif name == "evidence":
                    asked.append((item, stored["obs"]["min"]))
            texts = [prompt_of(text, item.question) for item, text in asked]
            assert texts == [render_prompt(text, item.question) for item, text in asked]
            expected += [("generate", text) for text in texts]
            for text in texts:
                expected += [("loglik", text), ("loglik", "Answer:")]
    _, context = ceiling
    assert [asked[:2] for asked in context.backend.asked] == expected


def test_the_options_reach_the_model_only_as_continuations(full, ceiling):
    _, context = ceiling
    contexts = {asked[1] for asked in context.backend.asked if asked[0] == "loglik"}
    assert not [text for text in contexts if "Options:" in text]
    scored = [asked[2] for asked in context.backend.asked if asked[0] == "loglik"]
    item = full[0].chosen()[0]
    assert scored[0] == scored[1] == tuple(f" {option}" for option in item.options)


def test_evidence_is_far_less_than_the_whole_stream(full, ceiling):
    """정보 전부를 준 것이 아니다: 정보가 고른 조각 말고도 있고 그 글은 모델에 가지 않았다."""
    _, context = ceiling
    world, item = full[0], full[0].chosen()[0]
    given = context.backend.asked[0][1]
    whole = [piece.text for piece in world.pieces]
    others = [text for text in whole if text not in given]
    assert len(others) >= len(whole) - len(item.evidence_stmts)


def test_the_main_line_and_the_side_line_are_scored_apart(full, monkeypatch):
    seen, real = [], scoring.aggregate

    def spy(state, scored, *, required):
        seen.append((state.mode, len(scored), len(required["in"])))
        return real(state, scored, required=required)

    monkeypatch.setattr(reading.scoring, "aggregate", spy)
    value, _ = measure(full[:1], "long.BS-1.all", knowing(full))
    assert seen == [
        ("gen", 20, 20), ("choice-pmi", 20, 20), ("gen", 5, 5), ("choice-pmi", 5, 5),
    ]  # fmt: skip
    assert value["pairs"] == 25


def test_the_two_revise_texts_cannot_share_one_scoring_call(full):
    world = full[0]
    item = next(item for item in world.chosen() if item.type == "revise")
    answer = Answer(item.gold, item.gold, "answer")
    with pytest.raises(FormatError):
        reading.score_call(world, "evidence", "gen", [(item, answer), (item, answer)])


def test_the_product_scores_without_judging(ceiling):
    value, _ = ceiling
    assert len(value["scored_calls"]) == 8
    for call in value["scored_calls"]:
        result = call["result"]
        assert result["invalid_reasons"] == []
        assert (result["status"], result["grade"]) == ("NOT RUN", 0)


def test_the_rows_of_the_ceiling(ceiling):
    value, _ = ceiling
    body = reading.summarize_bs1(results_of({("m0", "long.BS-1.all"): value}), "long")
    told = [(r["line"], r["mode"], r["type"], r["correct"], r["scored"], r["chance"])
            for r in body["models"]["m0"]["rows"]]  # fmt: skip
    assert told == [
        ("evidence", "gen", "recall", 10, 10, None),
        ("evidence", "gen", "combine", 10, 10, None),
        ("evidence", "gen", "revise", 10, 10, None),
        ("evidence", "gen", "transfer", 10, 10, None),
        ("evidence", "gen", "전체", 40, 40, None),
        ("evidence", "choice-pmi", "recall", 10, 10, "1/5"),
        ("evidence", "choice-pmi", "combine", 10, 10, "1/5"),
        ("evidence", "choice-pmi", "revise", 10, 10, "1/5"),
        ("evidence", "choice-pmi", "transfer", 10, 10, "1/5"),
        ("evidence", "choice-pmi", "전체", 40, 40, "1/5"),
        ("evidence-min", "gen", "revise(옛 문장 없음)", 10, 10, None),
        ("evidence-min", "choice-pmi", "revise(옛 문장 없음)", 10, 10, "1/5"),
    ]


def test_the_revise_and_total_rows_use_the_text_with_the_old_statement(full):
    """옛 문장까지 준 글에만 맞게 답하면 본줄은 맞고 곁줄은 틀린다."""
    known = knowing(full)

    class OnlyWithOld(known):
        def _answer(self, prompt):
            return super()._answer(prompt) if prompt in self.right else "not stated"

    OnlyWithOld.right = {
        prompt_of(
            files.read_oracle_ctx(world.folder / files.oracle_ctx_file(item.item_id))["obs"][
                "conflict" if item.type == "revise" else "min"
            ],
            item.question,
        )
        for world in full
        for item in world.chosen()
    }
    value, _ = measure(full, "long.BS-1.all", OnlyWithOld)
    same = value["revise_same_text"]  # 옛 문장이 근거와 한 조각에 있어 두 글이 같은 문항
    assert (same, value["revise_without_old_text"]) == (1, 0)
    body = reading.summarize_bs1(results_of({("m0", "long.BS-1.all"): value}), "long")
    for mode in MODES:
        main = {row["type"]: row["correct"] for row in rows_of(body, line="evidence", mode=mode)}
        assert (main["revise"], main["전체"]) == (10, 40)
        (side,) = rows_of(body, line="evidence-min", mode=mode)
        assert (side["correct"], side["scored"], side["hold_spurious"]) == (1, 10, 9)
    (note,) = [line for line in reading.render_bs1(body) if "글이 같은 revise 문항" in line]
    assert "문항 1개" in note and "없는 것 0개" in note


def test_the_quick_stage_asks_the_first_item_of_each_type(full):
    value, context = measure(full, "quick.BS-1.first", knowing(full))
    assert value["pairs"] == 8
    assert {call["line"] for call in value["scored_calls"]} == {"evidence"}
    first = [item.question for world in full for item in world.chosen(first_only=True)]
    asked = [a[1] for a in context.backend.asked if a[0] == "generate"]
    assert [text.split("Question: ")[1].split("\n")[0] for text in asked] == first


def test_a_failed_format_is_asked_again_and_counted(small):
    """첫 세계의 넷은 두 번 다 비었고(곁줄 하나까지 다섯), 둘째 세계의 넷은 다시 물어 답했다."""
    replies = ["", ""] * 5 + ["", "not stated"] * 5
    value, _ = measure(small, "long.BS-1.all", replies=replies)
    body = reading.summarize_bs1(results_of({("m0", "long.BS-1.all"): value}), "long")
    (total,) = rows_of(body, line="evidence", mode="gen", type="전체")
    assert (total["asked"], total["retried"]) == (8, 8)
    assert (total["format_fail"], total["hold_spurious"], total["scored"]) == (4, 4, 8)


def test_a_revise_item_without_an_old_text_uses_the_same_text_twice(small, monkeypatch):
    monkeypatch.setattr(worlds.World, "evidence", lambda self, item_id: ("Only this.", None))
    value, context = measure(small[:1], "long.BS-1.all")
    assert (value["revise_without_old_text"], value["revise_same_text"]) == (1, 1)
    assert value["pairs"] == 5
    prompts = [a[1] for a in context.backend.asked if a[0] == "generate"]
    assert all(text.startswith("Only this.\nQuestion:") for text in prompts)


# --- 빠른 단계와 긴 단계 -----------------------------------------------------------------


def _with_scores(cond):
    return cond, (0.0,) * 5


def test_the_answers_of_the_two_stages_are_compared_by_mode(small):
    """대역이 두 단계에서 서로 다른 후보에 높은 점수를 준다. choice-pmi의 글은 둘 다 비어 있어 글로
    견주면 달라진 것이 0이 된다.
    """
    low, high = (-1.0, -9.0, -9.0, -9.0, -9.0), (-9.0, -9.0, -9.0, -1.0, -9.0)
    quick, _ = measure(small, "quick.BS-1.first", scores=_with_scores(low))
    long, _ = measure(small, "long.BS-1.all", scores=_with_scores(high))
    given = [p for call in calls_of(quick, "evidence", "choice-pmi") for p in call["predictions"]]
    assert {p["raw_text"] for p in given} == {""}
    parts = {("m0", "quick.BS-1.first"): quick, ("m0", "long.BS-1.all"): long}
    found = reading.summarize_bs1(results_of(parts), "long")["models"]["m0"]
    assert found["quick_and_long_reason"] is None
    assert found["quick_and_long"] == {
        "gen": {"compared": 8, "changed": 0},
        "choice-pmi": {"compared": 8, "changed": 8},
    }


def test_only_the_items_that_answered_otherwise_are_counted(small):
    quick, _ = measure(small, "quick.BS-1.first", replies=["glowed"] * 8)
    long, _ = measure(small, "long.BS-1.all", replies=["sank"] + ["glowed"] * 9)
    assert reading.compare_answers(quick, long, "gen") == {"compared": 8, "changed": 1}


@pytest.mark.parametrize("quick, told", [(None, "돌지 않음"), ("error", "error")])
def test_without_a_quick_stage_nothing_is_compared(small, quick, told):
    long, _ = measure(small, "long.BS-1.all")
    parts = {("m0", "long.BS-1.all"): long}
    if quick is not None:
        parts["m0", "quick.BS-1.first"] = quick
    body = reading.summarize_bs1(results_of(parts), "long")
    found = body["models"]["m0"]
    assert found["quick_and_long"] == {"gen": None, "choice-pmi": None}
    assert "빠른 단계" in found["quick_and_long_reason"] and told in found["quick_and_long_reason"]
    assert any("견주지 않음" in line for line in reading.render_bs1(body))


# --- BS-2: 정보 없음과 정답 prior ----------------------------------------------------------


def test_without_evidence_the_model_reads_only_the_question(small):
    _, context = measure(small, "long.BS-2.no-evidence")
    items = [item for world in small for item in world.chosen()]
    asked = context.backend.asked
    prompts = [a[1] for a in asked if a[0] == "generate"]
    assert prompts == [prompt_of("", item.question) for item in items]
    contexts = [a[1] for a in asked if a[0] == "loglik"]
    assert contexts == [t for p in prompts for t in (p, "Answer:")]


# 조건부가 큰 것은 0번, 사전이 큰 것은 1번, 뺀 값(-1+9=8)이 큰 것은 3번이다
APART = ((-0.5, -2.0, -3.0, -1.0, -4.0), (-3.0, -0.1, -5.0, -9.0, -4.0))


def test_the_prior_alone_picks_the_option_with_the_largest_prior(small):
    value, context = measure(small, "long.BS-2.no-evidence", scores=APART)

    def picks(line):
        return [
            choice_pmi_pick(Prediction.from_record(p).logprobs_by_option)
            for call in calls_of(value, line, "choice-pmi")
            for p in call["predictions"]
        ]

    assert picks("no-evidence") == [3] * 8
    assert picks("prior-only") == [1] * 8
    items = [item for world in small for item in world.chosen()]
    for line, at in (("no-evidence", 3), ("prior-only", 1)):
        right = sum(
            call["result"]["tiers"]["in"]["by_type"][kind]["correct"]
            for call in calls_of(value, line, "choice-pmi")
            for kind in TYPES
        )
        assert right == sum(i.options[at] == i.gold_by_cell["obs/in"] for i in items)
    # 문항마다 생성 한 번, 조건부 다섯, 사전 다섯. prior만의 줄은 호출을 더하지 않는다
    kinds = Counter(row["call_kind"] for row in context.rows)
    assert kinds == {"generate": 8, "loglik": 80}


def test_the_prior_alone_leaves_an_unavailable_answer_as_it_is():
    answer = Answer("", None, "unavailable")
    assert reading.prior_only(answer) is answer


# --- BS-2: 무관한 조각 --------------------------------------------------------------------


ITEM = SimpleNamespace(
    item_id="item", evidence_stmts=("e1", "e2"), superseded_stmts=("old",), anti_stmts=("anti",)
)
# 근거가 든 조각은 둘이다. free 여섯은 두 개씩 세 묶음이 된다
HELD = [
    ("p-e1", ("e1", "x0")), ("p-a", ("a",)), ("p-b", ("b",)), ("p-old", ("old",)), ("p-c", ("c",)),
    ("p-e2", ("e2",)), ("p-d", ("d",)), ("p-anti", ("anti", "x1")), ("p-e", ("e",)),
    ("p-f", ("f",)),
]  # fmt: skip


def _groups():
    """정해진 차례의 묶음 셋. 차례는 sha256(문항 id, 줄바꿈, 조각 id)이고 묶음 안은 원래 순서다."""
    free = ["p-a", "p-b", "p-c", "p-d", "p-e", "p-f"]
    order = sorted(free, key=lambda name: hashlib.sha256(f"item\n{name}".encode()).hexdigest())
    return [tuple(sorted(order[at : at + 2])) for at in (0, 2, 4)]


def _stmts(group):
    return [name.removeprefix("p-") for name in group]


def test_the_first_group_is_taken_when_nothing_is_settled():
    asked = []
    found = reading.pick_unrelated(ITEM, HELD, lambda stmts: asked.append(stmts))
    assert found == reading.Pick(_groups()[0], 0)
    assert asked == [_stmts(_groups()[0])]


def test_a_group_that_settles_the_answer_is_thrown_away():
    first = _stmts(_groups()[0])
    found = reading.pick_unrelated(ITEM, HELD, lambda stmts: "glowed" if stmts == first else None)
    assert found == reading.Pick(_groups()[1], 1)


@pytest.mark.parametrize("error", [ReplayError, AmbiguousAnswer])
def test_a_group_that_contradicts_itself_is_thrown_away(error):
    first = _stmts(_groups()[0])

    def answer(stmts):
        if stmts == first:
            raise error("two values")

    assert reading.pick_unrelated(ITEM, HELD, answer) == reading.Pick(_groups()[1], 1)


def test_nothing_is_picked_when_every_group_settles_the_answer():
    found = reading.pick_unrelated(ITEM, HELD, lambda stmts: "glowed")
    assert found == reading.Pick(None, 3)


def test_a_group_smaller_than_the_evidence_is_not_used():
    found = reading.pick_unrelated(ITEM, HELD[:2] + HELD[5:6], lambda stmts: None)
    assert found == reading.Pick(None, 0)


def test_an_item_without_evidence_in_the_cell_is_an_error():
    with pytest.raises(ValueError, match="item"):
        reading.pick_unrelated(ITEM, HELD[1:5], lambda stmts: None)


def test_the_unrelated_pieces_of_real_items(full):
    for world in full:
        held = [(piece.piece_id, world.stmts[piece.piece_id]) for piece in world.pieces]
        stmts_of = dict(held)
        firsts = {item.item_id for item in world.chosen(first_only=True)}
        for item in world.chosen():
            answer = partial(world.answer_from, item.item_id)
            found = reading.pick_unrelated(item, held, answer)
            assert found == reading.pick_unrelated(item, held, answer)
            if item.item_id in firsts:
                assert found.piece_ids is not None and found.discarded == 0
            told = [stmt for piece_id in found.piece_ids for stmt in stmts_of[piece_id]]
            related = {*item.evidence_stmts, *item.superseded_stmts, *item.anti_stmts}
            assert not related & set(told)
            assert world.answer_from(item.item_id, told) is None
            size = sum(bool(set(stmts) & set(item.evidence_stmts)) for _, stmts in held)
            assert len(found.piece_ids) == len(set(found.piece_ids)) == size > 0


def test_the_replay_settles_the_answer_when_all_the_pieces_are_known(small):
    """`answer_from`이 늘 None이어서 묶음이 받아진 것이 아니다."""
    for world in small:
        known = [stmt for piece in world.pieces for stmt in world.stmts[piece.piece_id]]
        for item in world.chosen():
            assert world.answer_from(item.item_id, list(dict.fromkeys(known))) is not None


def test_the_model_reads_the_unrelated_pieces_in_their_order(small):
    value, context = measure(small, "long.BS-2.unrelated")
    assert [pick["discarded"] for pick in value["picks"]] == [0] * 8
    items = [item for world in small for item in world.chosen()]
    text_of = {p.piece_id: p.text for world in small for p in world.pieces}
    order = {p.piece_id: at for world in small for at, p in enumerate(world.pieces)}
    prompts = [a[1] for a in context.backend.asked if a[0] == "generate"]
    assert len(prompts) == 8
    for item, pick, prompt in zip(items, value["picks"], prompts, strict=True):
        assert pick["item_id"] == item.item_id
        assert pick["piece_ids"] == sorted(pick["piece_ids"], key=order.get)
        text = "\n".join(text_of[piece_id] for piece_id in pick["piece_ids"])
        assert prompt == prompt_of(text, item.question)


def test_an_item_without_unrelated_pieces_is_left_out_and_counted(small, monkeypatch):
    left_out = {item.item_id for item in small[0].chosen()} | {small[1].chosen()[0].item_id}
    real = reading.pick_unrelated

    def pick(item, pieces, answer_from):
        if item.item_id in left_out:
            return reading.Pick(None, 2)
        return real(item, pieces, answer_from)

    monkeypatch.setattr(reading, "pick_unrelated", pick)
    value, context = measure(small, "long.BS-2.unrelated")
    assert len([a for a in context.backend.asked if a[0] == "generate"]) == 3
    assert [p["note"] for p in value["picks"]] == ["고르지 못함"] * 5 + [None] * 3
    first, second = calls_of(value, "unrelated", "gen")
    assert (first["asked"], first["result"], first["note"]) == (0, None, "물은 문항 없음")
    assert second["asked"] == 3
    body = reading.summarize_bs2(results_of({("m0", "long.BS-2.unrelated"): value}), "long")
    assert body["models"]["m0"]["picks"] == {"items": 8, "not_picked": 5, "discarded_groups": 10}
    (total,) = rows_of(body, mode="gen", type="전체")
    assert (total["scored"], total["worlds_without_questions"]) == (3, 1)
    assert (total["worlds_in_mean"], total["worlds_without_score"]) == (1, 1)


def test_nothing_asked_is_not_sent_to_the_scorer(small, monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError("aggregate was called")

    monkeypatch.setattr(reading.scoring, "aggregate", never)
    call = reading.score_call(small[0], "unrelated", "gen", [])
    assert (call["note"], call["result"], call["predictions"]) == ("물은 문항 없음", None, [])


# --- 합과 구간 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "correct, low, high", [(0, 0.0, 0.2775), (5, 0.2366, 0.7634), (10, 0.7225, 1.0)]
)
def test_the_wilson_interval_of_ten(correct, low, high):
    found = stats.wilson(correct, 10)
    assert [round(value, 4) for value in found] == [low, high]


def test_the_pooled_rate_is_not_the_mean_of_the_worlds():
    found = stats.pool([(1, 1), (0, 3)])
    assert (found["correct"], found["scored"], found["rate"]) == (1, 4, 0.25)
    assert (found["world_mean"], found["worlds_in_mean"]) == (0.5, 2)


def test_a_world_without_a_score_is_left_out_of_the_mean_and_counted():
    found = stats.pool([(1, 2), (0, 0), (2, 2)])
    assert (found["correct"], found["scored"], found["world_mean"]) == (3, 4, 0.75)
    assert (found["worlds_in_mean"], found["worlds_without_score"]) == (2, 1)
    empty = stats.pool([(0, 0)])
    assert (empty["rate"], empty["wilson95"], empty["world_mean"]) == (None, None, None)
    assert (stats.number(None), stats.interval(None)) == ("-", "-")


def _marks(**categories):
    return {
        (1, name): {"type": kind, "category": category}
        for name, (kind, category) in categories.items()
    }


def test_the_difference_uses_the_items_scored_on_both_sides():
    first = _marks(
        a=("recall", "correct"), b=("recall", "correct"), c=("recall", "wrong"),
        d=("recall", "correct"), e=("combine", "correct"), f=("recall", "unavailable"),
    )  # fmt: skip
    second = _marks(
        a=("recall", "wrong"), b=("recall", "correct"), c=("recall", "format_fail"),
        d=("recall", "unavailable"), e=("combine", "wrong"), f=("recall", "correct"),
        g=("recall", "correct"),
    )  # fmt: skip
    # recall은 a, b, c만 두 쪽에서 채점됐다: 2/3 − 1/3
    found = reading.paired_difference(first, second, ("recall",))
    assert (found["pairs"], found["bs1_correct"], found["bs2_correct"]) == (3, 2, 1)
    assert found["difference"] == pytest.approx(1 / 3)
    assert reading.paired_difference(first, second, ("recall", "combine"))["pairs"] == 4
    nothing = reading.paired_difference(first, {}, ("recall",))
    assert (nothing["pairs"], nothing["difference"]) == (0, None)


def test_the_floor_table_has_the_difference_from_the_ceiling(full, ceiling):
    floor, _ = measure(full, "long.BS-2.no-evidence", replies=["not stated"] * 40)
    parts = {("m0", "long.BS-1.all"): ceiling[0], ("m0", "long.BS-2.no-evidence"): floor}
    body = reading.summarize_bs2(results_of(parts), "long")
    (recall,) = rows_of(body, line="no-evidence", mode="gen", type="recall")
    assert (recall["correct"], recall["scored"], recall["hold_spurious"]) == (0, 10, 10)
    assert recall["against_bs1"] == {
        "pairs": 10, "bs1_correct": 10, "bs2_correct": 0, "difference": 1.0,
    }  # fmt: skip
    lines = reading.render_bs2(body)
    row = next(line for line in lines if line.startswith("| m0 | 근거 없음 | gen | recall |"))
    assert row == (
        "| m0 | 근거 없음 | gen | recall | 0 / 10 [0.000, 0.278] | 0.000 (세계 2개) | 0 | 0 | 10 | 0 "
        "| - | +1.000 (10 − 0, 짝 10) |"
    )
    assert body["models"]["m0"]["no_value"] == {"unrelated": "돌지 않음"}


def test_without_a_ceiling_there_is_no_difference(small):
    floor, _ = measure(small, "long.BS-2.no-evidence")
    parts = {("m0", "long.BS-2.no-evidence"): floor, ("m0", "long.BS-1.all"): "error"}
    body = reading.summarize_bs2(results_of(parts), "long")
    assert {row["against_bs1"] for row in body["models"]["m0"]["rows"]} == {None}
    assert "error" in body["models"]["m0"]["against_bs1_reason"]
    assert any("BS-1과의 차를 내지 않음" in line for line in reading.render_bs2(body))


def test_an_answer_that_did_not_fit_is_not_scored(small):
    value, context = measure(small, "long.BS-2.no-evidence", served_w=10)
    assert context.backend.asked == []
    body = reading.summarize_bs2(results_of({("m0", "long.BS-2.no-evidence"): value}), "long")
    (total,) = rows_of(body, line="no-evidence", mode="gen", type="전체")
    assert (total["unavailable"], total["scored"], total["rate"]) == (8, 0, None)
    assert (total["worlds_in_mean"], total["worlds_without_score"]) == (0, 2)
    for call in value["scored_calls"]:
        assert call["result"]["invalid_reasons"] == []

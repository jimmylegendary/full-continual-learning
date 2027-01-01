"""기반 선택 실험의 BS-1(천장)과 BS-2(바닥): 문항, 모델에 준 글, 무관한 조각, 채점, 합과 구간.

세계는 시험용 tokenizer(`python -m tests.p0.tiny_model --world-names`와 같은 것)로 실제 생성기가 만든 dev의
처음 두 세계다. 모델 자리에는 답과 점수를 손으로 정한 `ScriptedBackend`를 실제 어댑터와 실제 채점에 끼운다.
기대값은 손으로 센 것이다. 실제 가중치, 실제 tokenizer로 만든 세계, GPU는 NOT RUN이다.
"""

from __future__ import annotations

import hashlib
import shutil
from collections import Counter
from functools import partial
from types import SimpleNamespace

import pytest

from experiments.p0.spike import cli, reading, registry, report, stats, worlds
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
from tests.p0.test_audit_checks import rehash

TYPES = ("recall", "combine", "revise", "transfer")
SEEDS = (1000000, 1000001)
MODES = ("gen", "choice-gen", "choice-pmi")


def test_modes_order_ends_with_choice_pmi():
    assert reading.MODES == ("gen", "choice-gen", "choice-pmi")
    assert reading.MODES[-1] == "choice-pmi"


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


def prompt_of(text, question, options=None):
    """손으로 적은 생성 틀. 근거 글이 없으면 물음부터다."""
    head = (
        f"Question: {question}\n"
        "If the information does not say, answer exactly: not stated.\n"
    )
    body = f"{head}Answer:" if options is None else f"{head}Options: {' | '.join(options)}\nAnswer:"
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
    return measure(full, "long.BS-1.obs", knowing(full))


@pytest.fixture(scope="module")
def ceiling_doc(full):
    return measure(full, "long.BS-1.doc", knowing(full))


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
            choice_texts = [prompt_of(text, item.question, item.options) for item, text in asked]
            assert texts == [render_prompt(text, item.question) for item, text in asked]
            assert choice_texts == [
                render_prompt(text, item.question, item.options) for item, text in asked
            ]
            expected += [("generate", text) for text in texts]
            expected += [("generate", text) for text in choice_texts]
            for text in texts:
                expected += [("loglik", text), ("loglik", "Answer:")]
    _, context = ceiling
    assert [asked[:2] for asked in context.backend.asked] == expected


def test_doc_ceiling_reads_doc_evidence_and_same_items_without_side_line(
    full, ceiling, ceiling_doc
):
    """문서 자식은 obs와 같은 문항을 문서 근거 글로만 묻고 곁줄이 없다."""
    expected, differs = [], 0
    for world in full:
        asked = []
        for item in world.chosen():
            stored = files.read_oracle_ctx(world.folder / files.oracle_ctx_file(item.item_id))
            obs_text = stored["obs"]["conflict" if item.type == "revise" else "min"]
            doc_text = stored["doc"]["conflict" if item.type == "revise" else "min"]
            if doc_text is None:
                doc_text = stored["doc"]["min"]
            differs += doc_text != obs_text
            asked.append((item, doc_text))
        texts = [prompt_of(text, item.question) for item, text in asked]
        choice_texts = [prompt_of(text, item.question, item.options) for item, text in asked]
        expected += [("generate", text) for text in texts]
        expected += [("generate", text) for text in choice_texts]
        for text in texts:
            expected += [("loglik", text), ("loglik", "Answer:")]
    assert differs > 0
    value, context = ceiling_doc
    assert [asked[:2] for asked in context.backend.asked] == expected
    assert value["pairs"] == 40
    assert {call["line"] for call in value["scored_calls"]} == {"evidence"}
    assert {call["rendering"] for call in value["scored_calls"]} == {"doc"}
    for mode in MODES:
        obs_ids = [
            (c["seed"], [p["item_id"] for p in c["predictions"]])
            for c in calls_of(ceiling[0], "evidence", mode)
        ]
        doc_ids = [
            (c["seed"], [p["item_id"] for p in c["predictions"]])
            for c in calls_of(value, "evidence", mode)
        ]
        assert doc_ids == obs_ids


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
    seen, details, real = [], [], scoring.aggregate

    def spy(state, scored, *, required):
        scored = list(scored)
        seen.append((state.rendering, state.mode, len(scored), sum(map(len, required.values()))))
        details.append(
            {
                "rendering": state.rendering,
                "required": {tier: set(item_ids) for tier, item_ids in required.items()},
                "predictions": [
                    (entry.prediction.item_id, entry.prediction.tier) for entry in scored
                ],
            }
        )
        return real(state, scored, required=required)

    monkeypatch.setattr(reading.scoring, "aggregate", spy)
    obs_value, _ = measure(full[:1], "long.BS-1.obs", knowing(full))
    doc_value, _ = measure(full[:1], "long.BS-1.doc", knowing(full))
    assert seen == [
        ("obs", "gen", 20, 20), ("obs", "choice-gen", 20, 20), ("obs", "choice-pmi", 20, 20),
        ("obs", "gen", 5, 5), ("obs", "choice-gen", 5, 5), ("obs", "choice-pmi", 5, 5),
        ("doc", "gen", 20, 20), ("doc", "choice-gen", 20, 20), ("doc", "choice-pmi", 20, 20),
    ]  # fmt: skip
    assert (obs_value["pairs"], doc_value["pairs"]) == (25, 20)

    world = full[0]
    main_ids = {item.item_id for item in world.chosen()}
    side_ids = {item.item_id for item in world.chosen() if item.type == "revise"}
    obs_calls = [call for call in details if call["rendering"] == "obs"]
    assert len(obs_calls) == 6
    for call, expected_ids in zip(obs_calls, [main_ids] * 3 + [side_ids] * 3, strict=True):
        assert set(call["required"]) == {"in"}
        assert call["required"]["in"] == expected_ids
        assert {item_id for item_id, _ in call["predictions"]} == expected_ids
        assert all(tier == "in" for _, tier in call["predictions"])

    doc_groups: dict[str, set[str]] = {}
    for item in world.chosen():
        doc_tier = next(
            tier for tier in ("in", "near", "over2") if f"doc/{tier}" in item.valid_cells
        )
        doc_groups.setdefault(doc_tier, set()).add(item.item_id)
    doc_calls = [call for call in details if call["rendering"] == "doc"]
    assert len(doc_calls) == 3
    expected_doc_pairs = {
        (item_id, tier) for tier, item_ids in doc_groups.items() for item_id in item_ids
    }
    for call in doc_calls:
        assert call["required"] == doc_groups
        assert set(call["predictions"]) == expected_doc_pairs


def test_the_two_revise_texts_cannot_share_one_scoring_call(full):
    world = full[0]
    item = next(item for item in world.chosen() if item.type == "revise")
    answer = Answer(item.gold, item.gold, "answer")
    with pytest.raises(FormatError):
        reading.score_call(world, "evidence", "gen", [(item, answer), (item, answer)])


def test_the_product_scores_without_judging(ceiling, ceiling_doc):
    obs_value, _ = ceiling
    doc_value, _ = ceiling_doc
    assert len(obs_value["scored_calls"]) == 12
    assert len(doc_value["scored_calls"]) == 6
    for call in obs_value["scored_calls"] + doc_value["scored_calls"]:
        result = call["result"]
        assert result["invalid_reasons"] == []
        assert (result["status"], result["grade"]) == ("NOT RUN", 0)


def test_the_rows_of_the_ceiling(ceiling, ceiling_doc):
    parts = {("m0", "long.BS-1.obs"): ceiling[0], ("m0", "long.BS-1.doc"): ceiling_doc[0]}
    body = reading.summarize_bs1(results_of(parts), "long")
    told = [
        (r["rendering"], r["line"], r["mode"], r["type"], r["correct"], r["scored"], r["chance"])
        for r in body["models"]["m0"]["rows"]
    ]
    assert told == [
        ("obs", "evidence", "gen", "recall", 10, 10, None),
        ("obs", "evidence", "gen", "combine", 10, 10, None),
        ("obs", "evidence", "gen", "revise", 10, 10, None),
        ("obs", "evidence", "gen", "transfer", 10, 10, None),
        ("obs", "evidence", "gen", "전체", 40, 40, None),
        ("obs", "evidence", "choice-gen", "recall", 10, 10, "1/5"),
        ("obs", "evidence", "choice-gen", "combine", 10, 10, "1/5"),
        ("obs", "evidence", "choice-gen", "revise", 10, 10, "1/5"),
        ("obs", "evidence", "choice-gen", "transfer", 10, 10, "1/5"),
        ("obs", "evidence", "choice-gen", "전체", 40, 40, "1/5"),
        ("obs", "evidence", "choice-pmi", "recall", 10, 10, "1/5"),
        ("obs", "evidence", "choice-pmi", "combine", 10, 10, "1/5"),
        ("obs", "evidence", "choice-pmi", "revise", 10, 10, "1/5"),
        ("obs", "evidence", "choice-pmi", "transfer", 10, 10, "1/5"),
        ("obs", "evidence", "choice-pmi", "전체", 40, 40, "1/5"),
        ("obs", "evidence-min", "gen", "revise(옛 문장 없음)", 10, 10, None),
        ("obs", "evidence-min", "choice-gen", "revise(옛 문장 없음)", 10, 10, "1/5"),
        ("obs", "evidence-min", "choice-pmi", "revise(옛 문장 없음)", 10, 10, "1/5"),
        ("doc", "evidence", "gen", "recall", 10, 10, None),
        ("doc", "evidence", "gen", "combine", 10, 10, None),
        ("doc", "evidence", "gen", "revise", 10, 10, None),
        ("doc", "evidence", "gen", "transfer", 10, 10, None),
        ("doc", "evidence", "gen", "전체", 40, 40, None),
        ("doc", "evidence", "choice-gen", "recall", 10, 10, "1/5"),
        ("doc", "evidence", "choice-gen", "combine", 10, 10, "1/5"),
        ("doc", "evidence", "choice-gen", "revise", 10, 10, "1/5"),
        ("doc", "evidence", "choice-gen", "transfer", 10, 10, "1/5"),
        ("doc", "evidence", "choice-gen", "전체", 40, 40, "1/5"),
        ("doc", "evidence", "choice-pmi", "recall", 10, 10, "1/5"),
        ("doc", "evidence", "choice-pmi", "combine", 10, 10, "1/5"),
        ("doc", "evidence", "choice-pmi", "revise", 10, 10, "1/5"),
        ("doc", "evidence", "choice-pmi", "transfer", 10, 10, "1/5"),
        ("doc", "evidence", "choice-pmi", "전체", 40, 40, "1/5"),
    ]


def _texts(world, item) -> dict:
    return files.read_oracle_ctx(world.folder / files.oracle_ctx_file(item.item_id))["obs"]


@pytest.fixture
def with_one_text(full, tmp_path):
    """첫 세계의 사본에서 revise 문항 하나의 두 글(옛 문장을 뺀 것과 넣은 것)을 같게 한 두 세계.

    옛 문장이 근거와 한 조각에 있으면 생성기도 이렇게 적는다. 그런 문항이 고른 열에 드는지는 세계의
    추첨이라 하나를 꼭 둔다.
    """
    first, *rest = full
    root = tmp_path / "world"
    shutil.copytree(first.folder, root)
    item = next(item for item in first.chosen() if item.type == "revise")
    record = files.read_oracle_ctx(root / files.oracle_ctx_file(item.item_id))
    record["obs"]["min"] = record["obs"]["conflict"]
    files.write_oracle_ctx(root, record)
    rehash(root)
    row = {"seed": first.seed, "world_hash": files.world_hash(root), "item_ids": first.item_ids}
    return [worlds.World(root, row), *rest]


def test_the_revise_and_total_rows_use_the_text_with_the_old_statement(with_one_text):
    """옛 문장까지 준 글에만 맞게 답하면 본줄은 맞고 곁줄은 틀린다."""
    full = with_one_text
    revise = [_texts(world, i) for world in full for i in world.chosen() if i.type == "revise"]
    alike = sum(texts["min"] == texts["conflict"] for texts in revise)
    assert 1 <= alike < len(revise) == 10
    known = knowing(full)

    class OnlyWithOld(known):
        def _answer(self, prompt):
            return super()._answer(prompt) if prompt in self.right else "not stated"

    OnlyWithOld.right = {
        prompt_of(
            _texts(world, item)["conflict" if item.type == "revise" else "min"],
            item.question,
            opts,
        )
        for world in full
        for item in world.chosen()
        for opts in (None, item.options)
    }
    value, _ = measure(full, "long.BS-1.obs", OnlyWithOld)
    same = value["revise_same_text"]  # 옛 문장이 근거와 한 조각에 있어 두 글이 같은 문항
    assert (same, value["revise_without_old_text"]) == (alike, 0)
    body = reading.summarize_bs1(results_of({("m0", "long.BS-1.obs"): value}), "long")
    for mode in MODES:
        main = {
            row["type"]: row["correct"]
            for row in rows_of(body, rendering="obs", line="evidence", mode=mode)
        }
        assert (main["revise"], main["전체"]) == (10, 40)
        (side,) = rows_of(body, rendering="obs", line="evidence-min", mode=mode)
        told = side["correct"], side["scored"], side["hold_spurious"]
        assert told == (alike, 10, 10 - alike)
    (note,) = [line for line in reading.render_bs1(body) if "글이 같은 revise 문항" in line]
    assert f"문항 {alike}개" in note and "없는 것 0개" in note


def test_the_quick_stage_asks_the_first_item_of_each_type(full):
    value, context = measure(full, "quick.BS-1.first", knowing(full))
    assert value["pairs"] == 8
    assert {call["line"] for call in value["scored_calls"]} == {"evidence"}
    assert {call["rendering"] for call in value["scored_calls"]} == {"obs"}
    assert {call["mode"] for call in value["scored_calls"]} == set(MODES)
    first = [item.question for world in full for item in world.chosen(first_only=True)]
    asked = [a[1] for a in context.backend.asked if a[0] == "generate" and "Options:" not in a[1]]
    assert [text.split("Question: ")[1].split("\n")[0] for text in asked] == first


def test_a_failed_format_is_asked_again_and_counted(small):
    """첫 세계는 두 번 다 비었고(gen·choice-gen 각 5쌍), 둘째 세계는 다시 물어 답했다."""
    replies = ["", ""] * 10 + ["", "not stated"] * 10
    value, _ = measure(small, "long.BS-1.obs", replies=replies)
    body = reading.summarize_bs1(results_of({("m0", "long.BS-1.obs"): value}), "long")
    for mode in ("gen", "choice-gen"):
        (total,) = rows_of(body, rendering="obs", line="evidence", mode=mode, type="전체")
        assert (total["asked"], total["retried"]) == (8, 8)
        assert (total["format_fail"], total["hold_spurious"], total["scored"]) == (4, 4, 8)


def test_a_revise_item_without_an_old_text_uses_the_same_text_twice(small, monkeypatch):
    monkeypatch.setattr(
        worlds.World, "evidence", lambda self, item_id, rendering="obs": ("Only this.", None)
    )
    value, context = measure(small[:1], "long.BS-1.obs")
    assert (value["revise_without_old_text"], value["revise_same_text"]) == (1, 1)
    assert value["pairs"] == 5
    prompts = [a[1] for a in context.backend.asked if a[0] == "generate"]
    assert len(prompts) == 10 and all(text.startswith("Only this.\nQuestion:") for text in prompts)


# --- 문서 칸·정답 대조·깊이·choice-gen 채점 ------------------------------------------------


def test_choice_gen_scoring_matches_product_scorer(small):
    """같은 답을 제품 채점기에 준 결과와 score_call의 choice-gen 결과가 네 경우 모두 같다."""
    world = small[0]
    items = world.chosen()
    gold_item, wrong_item, hold_item, bad_item = items
    wrong_opt = next(opt for opt in wrong_item.options[:-1] if opt != wrong_item.gold)
    # bad_item의 값 영역에는 있으나 선택지 밖인 값(없으면 빈 글)
    if bad_item.value_domain == "person":
        out_of_options = next(
            (n for n in world.person_names if n not in bad_item.options), ""
        )
    else:
        from fcl.contracts import vocab

        domain_vals = set(vocab.VALUE_FORMS[bad_item.value_domain].values())
        out_of_options = next((v for v in sorted(domain_vals) if v not in bad_item.options), "")
    cases = [
        (gold_item, gold_item.gold, "correct"),
        (wrong_item, wrong_opt, "wrong"),
        (hold_item, "not stated", "hold_spurious"),
        (bad_item, out_of_options, "format_fail"),
    ]
    asked = [
        (item, Answer(text, text or None, "hold" if text == "not stated" else "answer"))
        for item, text, _ in cases
    ]
    call = reading.score_call(world, "evidence", "choice-gen", asked, rendering="obs")
    by_id = {entry["item_id"]: entry for entry in call["result"]["items"]}
    state = scoring.RunState("product", "choice-gen", "obs", "NOT RUN", 0, world_hash=world.world_hash)
    for item, text, expected_cat in cases:
        pred = Prediction(
            item.item_id, "in", text, (), "hold" if text == "not stated" else "answer", None, None
        )
        direct = scoring.match_prediction(item, pred, world.person_names, state)
        assert direct.category == expected_cat
        got = by_id[item.item_id]
        assert got["category"] == direct.category
        assert got["wrong_type"] == direct.wrong_type
        assert tuple(got["values"]) == direct.values
        assert got["hold_strict"] == direct.hold_strict
    # 빈 글도 형식 실패로 일치
    empty_pred = Prediction(bad_item.item_id, "in", "", (), "answer", None, None)
    empty_direct = scoring.match_prediction(bad_item, empty_pred, world.person_names, state)
    empty_call = reading.score_call(
        world, "evidence", "choice-gen", [(bad_item, Answer("", None, "answer"))], rendering="obs"
    )
    assert empty_call["result"]["items"][0]["category"] == empty_direct.category == "format_fail"


def _rewrite_items(root, transform):
    items = [item.to_record() for item in files.read_items(root / files.ITEMS_FILE)]
    changed_id = transform(items)
    files.write_items(root / files.ITEMS_FILE, [files.ItemRecord.from_record(r) for r in items])
    rehash(root)
    return changed_id


@pytest.mark.parametrize("kind", ["different_gold", "no_doc_cell"])
def test_doc_item_with_different_gold_or_no_doc_cell_is_refused(
    small, small_out, tmp_path, monkeypatch, capsys, kind
):
    """문서 정답 불일치 또는 유효한 문서 칸 없음은 시작 전 거부(종료 코드 2)이고 결과 폴더가 없다."""
    source = small[0]
    chosen_id = source.chosen()[0].item_id
    model_dir = tmp_path / "m0"
    model_dir.mkdir()
    shutil.copyfile(small_out.parent / "tokenizer/tokenizer.json", model_dir / "tokenizer.json")
    (model_dir / "RANDOM_INIT.json").write_text("{}")

    def mutate(items):
        for rec in items:
            if rec["item_id"] != chosen_id:
                continue
            if kind == "different_gold":
                other = next(opt for opt in rec["options"][:-1] if opt != rec["gold_by_cell"]["obs/in"])
                for cell in list(rec["gold_by_cell"]):
                    if cell.startswith("doc/"):
                        rec["gold_by_cell"][cell] = other
            else:
                rec["valid_cells"] = [c for c in rec["valid_cells"] if not c.startswith("doc/")]
                rec["gold_by_cell"] = {
                    c: v for c, v in rec["gold_by_cell"].items() if not c.startswith("doc/")
                }
            return chosen_id
        raise AssertionError("chosen item not found")

    def fake_generate(materials, seed, counter, folder):
        shutil.copytree(source.folder, folder)
        if seed == source.seed:
            _rewrite_items(folder, mutate)
        return files.world_hash(folder)

    monkeypatch.setattr(worlds.writer, "generate", fake_generate)
    out = tmp_path / "out"
    code = cli.main(
        ["run", "--rehearsal", "--small", "--device", "cpu", "--model-dir", str(model_dir), "--out", str(out)]
    )
    err = capsys.readouterr().err
    assert code == 2
    assert str(source.seed) in err and chosen_id in err
    assert not out.exists()


def test_doc_item_valid_only_from_near_is_scored_in_near_and_pooled(small, tmp_path):
    """가장 작은 유효 문서 칸이 near인 문항은 doc/near로 채점되고 종류의 합에 든다."""
    first, second = small
    root = tmp_path / "near-doc-world"
    shutil.copytree(first.folder, root)
    target = next(i for i in first.chosen() if "doc/in" in i.valid_cells and "doc/near" in i.valid_cells)

    def drop_doc_in(items):
        for rec in items:
            if rec["item_id"] == target.item_id:
                rec["valid_cells"] = [c for c in rec["valid_cells"] if c != "doc/in"]
                rec["gold_by_cell"].pop("doc/in", None)
                return target.item_id
        raise AssertionError("target not found")

    _rewrite_items(root, drop_doc_in)
    row = {"seed": first.seed, "world_hash": files.world_hash(root), "item_ids": first.item_ids}
    mutated = worlds.World(root, row)
    assert first.tier_for(target.item_id, "doc") == "in"
    assert mutated.tier_for(target.item_id, "doc") == "near"
    doc_tiers = worlds.check_doc_items(list(mutated.items.values()), mutated.item_ids, mutated.seed)
    assert doc_tiers[target.item_id] == "near"
    expected_near = sum(tier == "near" for tier in doc_tiers.values())

    value, _ = measure([mutated, second], "long.BS-1.doc", knowing([mutated, second]))
    for mode in MODES:
        first_call = calls_of(value, "evidence", mode)[0]
        pred = next(p for p in first_call["predictions"] if p["item_id"] == target.item_id)
        assert pred["tier"] == "near"
        assert "near" in first_call["result"]["tiers"]
        assert first_call["result"]["tiers"]["near"]["required"] == expected_near
        scored_target = next(
            entry for entry in first_call["result"]["items"] if entry["item_id"] == target.item_id
        )
        assert (scored_target["tier"], scored_target["category"]) == ("near", "correct")
    body = reading.summarize_bs1(results_of({("m0", "long.BS-1.doc"): value}), "long")
    for mode in MODES:
        (row_t,) = rows_of(body, rendering="doc", line="evidence", mode=mode, type=target.type)
        assert (row_t["correct"], row_t["scored"]) == (2, 2)


def test_hops_rows_match_hand_counts_and_sum_to_type_rows(ceiling, ceiling_doc):
    """손으로 적은 호출 결과(깊이 셋 이상)에서 깊이 줄이 손 셈과 같고 종류의 합과 같다."""

    def make_call(seed, rendering, mode, specs):
        # specs: list of (item_id, task_type, hops, category)
        items = [
            {
                "item_id": iid, "tier": "in", "type": kind, "category": cat, "retried": False,
            }
            for iid, kind, _, cat in specs
        ]
        by_type = {}
        for kind in TYPES:
            of = [i for i in items if i["type"] == kind]
            scored = sum(i["category"] not in ("unavailable", "INVALID") for i in of)
            correct = sum(i["category"] == "correct" for i in of)
            cats = Counter(i["category"] for i in of)
            by_type[kind] = {
                "n": len(of), "scored": scored, "correct": correct,
                "categories": {
                    "format_fail": cats["format_fail"],
                    "hold_spurious": cats["hold_spurious"],
                    "unavailable": cats["unavailable"],
                },
            }
        return {
            "seed": seed, "rendering": rendering, "line": "evidence", "mode": mode,
            "asked": len(items), "note": None,
            "hops": {iid: h for iid, _, h, _ in specs},
            "result": {"items": items, "tiers": {"in": {"by_type": by_type}}},
            "predictions": [],
        }

    # 세계 2개, 깊이 1·2·3·4 (넷). recall(hops 1), combine(hops 2, 3), transfer(hops 2, 3, 4), revise(hops 2)
    w0_specs = [
        ("r1", "recall", 1, "correct"),
        ("c1", "combine", 2, "correct"),
        ("c2", "combine", 3, "wrong"),
        ("v1", "revise", 2, "correct"),
        ("t1", "transfer", 2, "correct"),
        ("t2", "transfer", 3, "format_fail"),
        ("t3", "transfer", 4, "correct"),
    ]
    w1_specs = [
        ("r1", "recall", 1, "wrong"),
        ("c1", "combine", 2, "wrong"),
        ("c2", "combine", 3, "correct"),
        ("v1", "revise", 2, "unavailable"),
        ("t1", "transfer", 2, "wrong"),
        ("t2", "transfer", 3, "correct"),
        ("t3", "transfer", 4, "wrong"),
    ]
    obs_val = {
        "rendering": "obs", "pairs": 14, "revise_without_old_text": 0, "revise_same_text": 0,
        "scored_calls": [
            make_call(seed, "obs", mode, specs)
            for mode in MODES
            for seed, specs in ((1000000, w0_specs), (1000001, w1_specs))
        ],
    }
    doc_val = {
        "rendering": "doc", "pairs": 14, "revise_without_old_text": 0, "revise_same_text": 0,
        "scored_calls": [
            make_call(seed, "doc", mode, specs)
            for mode in MODES
            for seed, specs in ((1000000, w0_specs), (1000001, w1_specs))
        ],
    }
    body = reading.summarize_bs1(
        results_of({("m0", "long.BS-1.obs"): obs_val, ("m0", "long.BS-1.doc"): doc_val}), "long"
    )
    by_hops = body["models"]["m0"]["by_hops"]
    assert len({row["hops"] for row in by_hops}) == 4  # 깊이 1, 2, 3, 4
    expected_hand = {
        ("recall", 1): (1, 2, 2),
        ("combine", 2): (1, 2, 2),
        ("combine", 3): (1, 2, 2),
        ("revise", 2): (1, 1, 2),
        ("transfer", 2): (1, 2, 2),
        ("transfer", 3): (1, 2, 2),
        ("transfer", 4): (1, 2, 2),
    }
    for rendering in ("obs", "doc"):
        for mode in MODES:
            subset = [r for r in by_hops if (r["rendering"], r["mode"]) == (rendering, mode)]
            got = {(r["type"], r["hops"]): (r["correct"], r["scored"], r["asked"]) for r in subset}
            assert got == expected_hand
            for r in subset:
                assert r["wilson95"] == stats.wilson(r["correct"], r["scored"])
            for kind in TYPES:
                (type_row,) = rows_of(
                    body, rendering=rendering, line="evidence", mode=mode, type=kind
                )
                hop_rows = [r for r in subset if r["type"] == kind]
                assert sum(r["correct"] for r in hop_rows) == type_row["correct"]
                assert sum(r["scored"] for r in hop_rows) == type_row["scored"]
                assert sum(r["asked"] for r in hop_rows) == type_row["asked"]

    # 실제 생성 세계의 ceiling에서도 합이 일치한다
    real_body = reading.summarize_bs1(
        results_of({("m0", "long.BS-1.obs"): ceiling[0], ("m0", "long.BS-1.doc"): ceiling_doc[0]}),
        "long",
    )
    for rendering in ("obs", "doc"):
        for mode in MODES:
            for kind in TYPES:
                (type_row,) = rows_of(
                    real_body, rendering=rendering, line="evidence", mode=mode, type=kind
                )
                hop_rows = [
                    r for r in real_body["models"]["m0"]["by_hops"]
                    if (r["rendering"], r["mode"], r["type"]) == (rendering, mode, kind)
                ]
                assert hop_rows
                assert sum(r["correct"] for r in hop_rows) == type_row["correct"]
                assert sum(r["scored"] for r in hop_rows) == type_row["scored"]
                assert sum(r["asked"] for r in hop_rows) == type_row["asked"]


# --- 빠른 단계와 긴 단계 -----------------------------------------------------------------


def _with_scores(cond):
    return cond, (0.0,) * 5


def test_the_answers_of_the_two_stages_are_compared_by_mode(small):
    """대역이 두 단계에서 서로 다른 후보에 높은 점수를 준다. choice-pmi의 글은 둘 다 비어 있어 글로
    견주면 달라진 것이 0이 된다.
    """
    low, high = (-1.0, -9.0, -9.0, -9.0, -9.0), (-9.0, -9.0, -9.0, -1.0, -9.0)
    quick, _ = measure(small, "quick.BS-1.first", scores=_with_scores(low))
    long, _ = measure(small, "long.BS-1.obs", scores=_with_scores(high))
    given = [p for call in calls_of(quick, "evidence", "choice-pmi") for p in call["predictions"]]
    assert {p["raw_text"] for p in given} == {""}
    parts = {("m0", "quick.BS-1.first"): quick, ("m0", "long.BS-1.obs"): long}
    found = reading.summarize_bs1(results_of(parts), "long")["models"]["m0"]
    assert found["quick_and_long_reason"] is None
    assert found["quick_and_long"] == {
        "gen": {"compared": 8, "changed": 0},
        "choice-gen": {"compared": 8, "changed": 0},
        "choice-pmi": {"compared": 8, "changed": 8},
    }


def test_only_the_items_that_answered_otherwise_are_counted(small):
    quick, _ = measure(small, "quick.BS-1.first", replies=["glowed"] * 16)
    long, _ = measure(small, "long.BS-1.obs", replies=["sank"] + ["glowed"] * 19)
    assert reading.compare_answers(quick, long, "gen") == {"compared": 8, "changed": 1}
    assert reading.compare_answers(quick, long, "choice-gen") == {"compared": 8, "changed": 0}


def test_compare_answers_compares_choice_gen_by_text(small):
    """choice-gen의 답 하나만 다른 재료를 다르다고 센다(확률이 아니라 글로 견준다)."""
    # small은 세계당 evidence 4쌍(gen 4 + choice-gen 4) + evidence-min 1쌍(gen 1 + choice-gen 1)
    quick, _ = measure(small, "quick.BS-1.first", replies=["glowed"] * 16)
    # 첫 세계 evidence의 gen 4개는 그대로 glowed, choice-gen 첫 답만 sank
    long_replies = ["glowed"] * 4 + ["sank"] + ["glowed"] * 15
    long, _ = measure(small, "long.BS-1.obs", replies=long_replies)
    assert reading.compare_answers(quick, long, "gen") == {"compared": 8, "changed": 0}
    assert reading.compare_answers(quick, long, "choice-gen") == {"compared": 8, "changed": 1}
    assert reading.compare_answers(quick, long, "choice-pmi") == {"compared": 8, "changed": 0}


@pytest.mark.parametrize("quick, told", [(None, "돌지 않음"), ("error", "error")])
def test_without_a_quick_stage_nothing_is_compared(small, quick, told):
    long, _ = measure(small, "long.BS-1.obs")
    parts = {("m0", "long.BS-1.obs"): long}
    if quick is not None:
        parts["m0", "quick.BS-1.first"] = quick
    body = reading.summarize_bs1(results_of(parts), "long")
    found = body["models"]["m0"]
    assert found["quick_and_long"] == {"gen": None, "choice-gen": None, "choice-pmi": None}
    assert "빠른 단계" in found["quick_and_long_reason"] and told in found["quick_and_long_reason"]
    assert any("견주지 않음" in line for line in reading.render_bs1(body))


# --- BS-2: 정보 없음과 정답 prior ----------------------------------------------------------


def test_without_evidence_the_model_reads_only_the_question(small):
    _, context = measure(small, "long.BS-2.no-evidence")
    items = [item for world in small for item in world.chosen()]
    asked = context.backend.asked
    gen_prompts = [a[1] for a in asked if a[0] == "generate" and "Options:" not in a[1]]
    choice_prompts = [a[1] for a in asked if a[0] == "generate" and "Options:" in a[1]]
    assert gen_prompts == [prompt_of("", item.question) for item in items]
    assert choice_prompts == [prompt_of("", item.question, item.options) for item in items]
    contexts = [a[1] for a in asked if a[0] == "loglik"]
    assert contexts == [t for p in gen_prompts for t in (p, "Answer:")]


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
    assert {call["mode"] for call in calls_of(value, "prior-only")} == {"choice-pmi"}
    items = [item for world in small for item in world.chosen()]
    for line, at in (("no-evidence", 3), ("prior-only", 1)):
        right = sum(
            call["result"]["tiers"]["in"]["by_type"][kind]["correct"]
            for call in calls_of(value, line, "choice-pmi")
            for kind in TYPES
        )
        assert right == sum(i.options[at] == i.gold_by_cell["obs/in"] for i in items)
    # 문항마다 gen 생성 한 번, choice-gen 생성 한 번, 조건부 다섯, 사전 다섯. prior만의 줄은 호출을 더하지 않는다
    kinds = Counter(row["call_kind"] for row in context.rows)
    assert kinds == {"generate": 16, "loglik": 80}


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
    prompts = [a[1] for a in context.backend.asked if a[0] == "generate" and "Options:" not in a[1]]
    choice_prompts = [
        a[1] for a in context.backend.asked if a[0] == "generate" and "Options:" in a[1]
    ]
    assert len(prompts) == len(choice_prompts) == 8
    for item, pick, prompt, cprompt in zip(items, value["picks"], prompts, choice_prompts, strict=True):
        assert pick["item_id"] == item.item_id
        assert pick["piece_ids"] == sorted(pick["piece_ids"], key=order.get)
        text = "\n".join(text_of[piece_id] for piece_id in pick["piece_ids"])
        assert prompt == prompt_of(text, item.question)
        assert cprompt == prompt_of(text, item.question, item.options)


def test_an_item_without_unrelated_pieces_is_left_out_and_counted(small, monkeypatch):
    left_out = {item.item_id for item in small[0].chosen()} | {small[1].chosen()[0].item_id}
    real = reading.pick_unrelated

    def pick(item, pieces, answer_from):
        if item.item_id in left_out:
            return reading.Pick(None, 2)
        return real(item, pieces, answer_from)

    monkeypatch.setattr(reading, "pick_unrelated", pick)
    value, context = measure(small, "long.BS-2.unrelated")
    assert len([a for a in context.backend.asked if a[0] == "generate"]) == 6
    assert [p["note"] for p in value["picks"]] == ["고르지 못함"] * 5 + [None] * 3
    first, second = calls_of(value, "unrelated", "gen")
    assert (first["asked"], first["result"], first["note"]) == (0, None, "물은 문항 없음")
    assert second["asked"] == 3
    body = reading.summarize_bs2(results_of({("m0", "long.BS-2.unrelated"): value}), "long")
    assert body["models"]["m0"]["picks"] == {"items": 8, "not_picked": 5, "discarded_groups": 10}
    (total,) = rows_of(body, mode="gen", type="전체")
    assert (total["scored"], total["worlds_without_questions"]) == (3, 1)
    assert (total["worlds_in_mean"], total["worlds_without_score"]) == (1, 1)


def test_partial_unrelated_oom_keeps_picks_without_requiring_missing_calls(small):
    value, _ = measure(small, "long.BS-2.unrelated")
    value["scored_calls"] = value["scored_calls"][:1]
    first = small[0]
    part = {
        "stage": "long", "item": "BS-2", "config": "unrelated", "outcome": "oom",
        "value": value, "world_hashes": {str(first.seed): first.world_hash},
    }  # fmt: skip
    assert {pick["seed"] for pick in value["picks"]} == {world.seed for world in small}
    reading.validate_saved_value(
        part,
        "long.BS-2.unrelated.json",
        [world.seed for world in small],
        selected_items_by_seed={
            world.seed: [item.item_id for item in world.chosen()] for world in small
        },
        worlds_by_seed={world.seed: world for world in small},
    )


def test_a_normal_failed_pick_is_preserved_against_its_world(small, monkeypatch):
    real_answer = worlds.World.answer_from
    seed = small[0].seed

    def settled_for_first_world(world, item_id, stmts):
        if world.seed == seed:
            return "settled"
        return real_answer(world, item_id, stmts)

    monkeypatch.setattr(worlds.World, "answer_from", settled_for_first_world)
    value, _ = measure(small, "long.BS-2.unrelated")
    assert all(pick["piece_ids"] is None for pick in value["picks"] if pick["seed"] == seed)
    part = {
        "stage": "long", "item": "BS-2", "config": "unrelated", "outcome": "ok",
        "value": value,
        "world_hashes": {str(world.seed): world.world_hash for world in small},
    }  # fmt: skip
    reading.validate_saved_value(
        part,
        "long.BS-2.unrelated.json",
        [world.seed for world in small],
        selected_items_by_seed={
            world.seed: [item.item_id for item in world.chosen()] for world in small
        },
        worlds_by_seed={world.seed: world for world in small},
    )


@pytest.mark.parametrize("damage", ["discarded", "missing-piece"])
def test_successful_unrelated_pick_matches_its_actual_world(small, damage):
    value, _ = measure(small, "long.BS-2.unrelated")
    pick = next(row for row in value["picks"] if row["piece_ids"] is not None)
    if damage == "discarded":
        pick["discarded"] = 999
    else:
        pick["piece_ids"][0] = f"not-in-world-{pick['seed']}"
    part = {
        "stage": "long", "item": "BS-2", "config": "unrelated", "outcome": "ok",
        "value": value,
        "world_hashes": {str(world.seed): world.world_hash for world in small},
    }  # fmt: skip

    selected_items_by_seed = {
        world.seed: [item.item_id for item in world.chosen()]
        for world in small
    }
    with pytest.raises(reading.SavedValueError):
        reading.validate_saved_value(
            part,
            "long.BS-2.unrelated.json",
            [world.seed for world in small],
            selected_items_by_seed=selected_items_by_seed,
            worlds_by_seed={world.seed: world for world in small},
        )


def test_successful_unrelated_sample_cannot_disappear_with_empty_call_views(small):
    value, _ = measure(small, "long.BS-2.unrelated")
    value["picks"] = []
    value["scored_calls"] = [
        reading.score_call(world, reading.UNRELATED, mode, [])
        for world in small
        for mode in MODES
    ]
    part = {
        "stage": "long", "item": "BS-2", "config": "unrelated", "outcome": "ok",
        "value": value, "world_hashes": {str(world.seed): world.world_hash for world in small},
    }  # fmt: skip

    with pytest.raises(reading.SavedValueError):
        reading.validate_saved_value(
            part,
            "long.BS-2.unrelated.json",
            [world.seed for world in small],
            selected_items_by_seed={
                world.seed: [item.item_id for item in world.chosen()] for world in small
            },
            worlds_by_seed={world.seed: world for world in small},
        )


def test_successful_unrelated_rejects_a_failed_pick_outside_the_sample(small):
    value, _ = measure(small, "long.BS-2.unrelated")
    value["picks"].append(
        {
            "seed": small[0].seed, "item_id": "F1-q999", "piece_ids": None,
            "discarded": 999, "note": reading.NOT_PICKED,
        }
    )  # fmt: skip
    part = {
        "stage": "long", "item": "BS-2", "config": "unrelated", "outcome": "ok",
        "value": value, "world_hashes": {str(world.seed): world.world_hash for world in small},
    }  # fmt: skip

    with pytest.raises(reading.SavedValueError):
        reading.validate_saved_value(part, "long.BS-2.unrelated.json", [world.seed for world in small])


def test_successful_unrelated_rejects_duplicate_piece_ids_in_a_pick(small):
    value, _ = measure(small, "long.BS-2.unrelated")
    pick = next(row for row in value["picks"] if row["piece_ids"] is not None)
    pick["piece_ids"].append(pick["piece_ids"][0])
    part = {
        "stage": "long", "item": "BS-2", "config": "unrelated", "outcome": "ok",
        "value": value, "world_hashes": {str(world.seed): world.world_hash for world in small},
    }  # fmt: skip

    with pytest.raises(reading.SavedValueError):
        reading.validate_saved_value(part, "long.BS-2.unrelated.json", [world.seed for world in small])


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
    floor, _ = measure(full, "long.BS-2.no-evidence", replies=["not stated"] * 80)
    parts = {("m0", "long.BS-1.obs"): ceiling[0], ("m0", "long.BS-2.no-evidence"): floor}
    body = reading.summarize_bs2(results_of(parts), "long")
    (recall,) = rows_of(body, line="no-evidence", mode="gen", type="recall")
    assert (recall["correct"], recall["scored"], recall["hold_spurious"]) == (0, 10, 10)
    assert recall["against_bs1"] == {
        "pairs": 10, "bs1_correct": 10, "bs2_correct": 0, "difference": 1.0,
    }  # fmt: skip
    (cg_recall,) = rows_of(body, line="no-evidence", mode="choice-gen", type="recall")
    assert (cg_recall["chance"], cg_recall["against_bs1"]["difference"]) == ("1/5", 1.0)
    lines = reading.render_bs2(body)
    row = next(line for line in lines if line.startswith("| m0 | 근거 없음 | gen | recall |"))
    assert row == (
        "| m0 | 근거 없음 | gen | recall | 0 / 10 [0.000, 0.278] | 0.000 (세계 2개) | 0 | 0 | 10 | 0 "
        "| - | +1.000 (10 − 0, 짝 10) |"
    )
    assert body["models"]["m0"]["no_value"] == {"unrelated": "돌지 않음"}


def test_without_a_ceiling_there_is_no_difference(small):
    floor, _ = measure(small, "long.BS-2.no-evidence")
    parts = {("m0", "long.BS-2.no-evidence"): floor, ("m0", "long.BS-1.obs"): "error"}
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
